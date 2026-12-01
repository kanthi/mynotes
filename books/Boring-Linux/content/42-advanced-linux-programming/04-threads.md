---
title: 'Chapter 4: Threads'
---

# Chapter 4: Threads

Whereas `fork()` creates a new process with a separate virtual address space, **POSIX Threads (Pthreads)** create multiple execution streams inside the **same process**. All threads share the heap, global variables, and open file descriptors, while each thread maintains its own stack, register state, `errno`, and signal mask.

Compile and link multithreaded C programs with **`-pthread`** (which sets both compiler flags like `_REENTRANT` and links the pthread library):

```bash
gcc -std=c17 -Wall -Wextra -pthread -g worker.c -o worker
```

## Creating and Joining Threads

`pthread_create()` spawns a new thread running `void *(*start_routine)(void *)`. Every joinable thread **must** eventually be joined with `pthread_join()` (to reclaim its stack and return value) or created detached (`PTHREAD_CREATE_DETACHED` / `pthread_detach()`).

```c
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    int id;
    long limit;
    long result;
} WorkItem;

static void *sum_worker(void *arg) {
    WorkItem *item = (WorkItem *)arg;
    long sum = 0;
    for (long i = 1; i <= item->limit; i++) {
        sum += i;
    }
    item->result = sum;
    return item;
}

int main(void) {
    pthread_t threads[2];
    WorkItem items[2] = {
        { .id = 1, .limit = 100000, .result = 0 },
        { .id = 2, .limit = 200000, .result = 0 },
    };

    for (int i = 0; i < 2; i++) {
        if (pthread_create(&threads[i], NULL, sum_worker, &items[i]) != 0) {
            perror("pthread_create");
            return EXIT_FAILURE;
        }
    }

    for (int i = 0; i < 2; i++) {
        void *ret = NULL;
        pthread_join(threads[i], &ret);
        WorkItem *done = (WorkItem *)ret;
        printf("Worker %d sum = %ld\n", done->id, done->result);
    }
    return EXIT_SUCCESS;
}
```

## Synchronization Primitives

Because threads share mutable memory, unsynchronized concurrent writes produce **data races** (undefined behavior in C11/C17). Pthreads provides three core synchronization tools:

### 1. Mutexes (`pthread_mutex_t`)

A mutex enforces mutual exclusion around a critical section. Always keep lock scopes minimal, lock multiple mutexes in a **strict global order** to prevent deadlocks, and prefer `PTHREAD_MUTEX_INITIALIZER` for static mutexes.

### 2. Condition Variables (`pthread_cond_t`)

A condition variable lets a thread sleep atomically until shared state satisfies a predicate—eliminating CPU-burning spin loops.

> [!WARNING]
> Always check the condition inside a **`while` loop**, never an `if` statement! Both **spurious wakeups** and another thread consuming the item before you reacquire the mutex can make the condition false again when `pthread_cond_wait()` returns.

### Complete Producer-Consumer Queue with Mutex + Condition Variable

```c
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>

#define QUEUE_CAP 8

typedef struct {
    int buf[QUEUE_CAP];
    int head, tail, count;
    bool closed;
    pthread_mutex_t mu;
    pthread_cond_t not_empty;
    pthread_cond_t not_full;
} BoundedQueue;

static void queue_init(BoundedQueue *q) {
    q->head = q->tail = q->count = 0;
    q->closed = false;
    pthread_mutex_init(&q->mu, NULL);
    pthread_cond_init(&q->not_empty, NULL);
    pthread_cond_init(&q->not_full, NULL);
}

static void queue_push(BoundedQueue *q, int val) {
    pthread_mutex_lock(&q->mu);
    while (q->count == QUEUE_CAP) {
        pthread_cond_wait(&q->not_full, &q->mu);
    }
    q->buf[q->tail] = val;
    q->tail = (q->tail + 1) % QUEUE_CAP;
    q->count++;
    pthread_cond_signal(&q->not_empty);
    pthread_mutex_unlock(&q->mu);
}

static bool queue_pop(BoundedQueue *q, int *out) {
    pthread_mutex_lock(&q->mu);
    while (q->count == 0 && !q->closed) {
        pthread_cond_wait(&q->not_empty, &q->mu);
    }
    if (q->count == 0 && q->closed) {
        pthread_mutex_unlock(&q->mu);
        return false;
    }
    *out = q->buf[q->head];
    q->head = (q->head + 1) % QUEUE_CAP;
    q->count--;
    pthread_cond_signal(&q->not_full);
    pthread_mutex_unlock(&q->mu);
    return true;
}
```

### 3. Semaphores (`sem_t`)

POSIX unnamed semaphores (`<semaphore.h>`, `sem_init(&sem, 0, initial_count)`) maintain an atomic integer count. `sem_wait()` decrements (blocking if 0), and `sem_post()` increments (and is **async-signal-safe**, unlike `pthread_mutex_unlock()`).

## Thread-Specific Data and C11 `_Thread_local`

When each thread needs its own private instance of a variable (such as a per-thread scratch buffer or log file handle):

- **Modern C11/C17:** Use `_Thread_local int scratch_id = 0;` (zero API boilerplate, fast TLS register access).
- **Dynamic with destructor:** Use `pthread_key_create(&key, destructor)` + `pthread_setspecific()` / `pthread_getspecific()` when you need a cleanup callback invoked automatically on thread exit.

## Thread Cancellation and Cleanup Handlers

`pthread_cancel(tid)` requests cancellation of another thread, which takes effect at **cancellation points** (`read`, `sleep`, `pthread_cond_wait`, `pthread_testcancel`). Always pair cancellation-sensitive resource locks with `pthread_cleanup_push()` / `pthread_cleanup_pop()`—or better yet, avoid `pthread_cancel` in favor of a cooperative shutdown flag + condition variable broadcast!

## Threads vs. Processes: When to Choose Which

- **Use threads** when tasks share large in-memory data structures and need low-latency coordination.
- **Use processes (`fork`)** when fault isolation or security privilege separation matters (a segfault or memory corruption in one child process cannot crash or corrupt the parent or sibling workers).
