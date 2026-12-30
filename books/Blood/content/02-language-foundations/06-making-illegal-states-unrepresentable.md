# Making Illegal States Unrepresentable

Bugs rarely begin with a syntax error. They begin when a data structure allows combinations of fields that make no sense in the real world—a paid invoice with a zero total, a cancelled shipment that still has a carrier tracking number, or a theatre seat sold to two buyers at once.

Blood gives you four composable tools to push those invariants into the type system so invalid states cannot even be constructed: **sum types (`enum`)**, **smart constructors**, **`where` refinement types**, and **`linear` typestate transitions**.

## The Boolean-Flag Anti-Pattern

Consider a shipment record modeled with loose flags and optional fields:

```blood
struct LooseShipment {
    id: u64,
    packed: bool,
    dispatched: bool,
    cancelled: bool,
    tracking_code: str, // empty until dispatched, maybe?
}
```

With three booleans, there are $2^3 = 8$ flag combinations even though only four lifecycle states are legal. Nothing stops a function from setting `dispatched = true` and `cancelled = true` simultaneously, or reading `tracking_code` before dispatch.

## Replacing Flags with Algebraic Sum Types (`enum`)

Model each legal lifecycle stage as a distinct variant carrying **only** the data valid in that stage:

```blood
struct TrackingCode {
    value: str,
} where value.len() >= 6

enum Shipment {
    Draft { id: u64, item_count: u32 },
    Dispatched { id: u64, tracking: TrackingCode },
    Delivered { id: u64, tracking: TrackingCode, signed_by: str },
    Cancelled { id: u64, reason: str },
}

fn dispatch(s: Shipment, tracking: TrackingCode) -> Shipment fails { InvalidTransition } {
    match s {
        .Draft { id, .. } => Shipment.Dispatched { id, tracking },
        _ => fail InvalidTransition,
    }
}
```

Now:

- A `Draft` shipment **cannot** hold a `TrackingCode`.
- A `Dispatched` shipment **must** hold a validated `TrackingCode` of at least 6 bytes.
- A `Cancelled` shipment **cannot** be dispatched again without an explicit compiler-checked error path.

## Guarding Numeric Invariants with `where`

Sum types eliminate invalid combinations of *states*; `where` refinements eliminate invalid *values* within a state. For a bounded venue or storage bay where occupancy must never exceed capacity:

```blood
struct RoomBooking {
    capacity: u32,
    booked: u32,
} where booked <= capacity

fn reserve_one(room: RoomBooking) -> RoomBooking fails { RoomFull } {
    if room.booked == room.capacity {
        fail RoomFull
    }
    RoomBooking {
        capacity: room.capacity,
        booked: room.booked + 1,
    }.check?
}

fn cancel_one(room: RoomBooking) -> RoomBooking {
    let next = if room.booked > 0 { room.booked - 1 } else { 0 }
    RoomBooking {
        capacity: room.capacity,
        booked: next,
    }
}
```

Every function accepting a `RoomBooking` can rely on `booked <= capacity` without repeating defensive checks at every call site.

## Enforcing Protocol Order with `linear` Typestate

When an operation must happen **exactly once**—such as committing or rolling back a reservation hold, or closing an acquired lock—mark the token `linear`. Because a `linear` value cannot be silently dropped or duplicated, the compiler guarantees every code path resolves the state:

- **One-shot transitions:** Passing a `linear SeatHold` by `move` into `confirm(move hold)` or `release(move hold)` consumes the hold so it can never be confirmed twice.
- **No forgotten cleanup:** Returning early without consuming the `linear` token is a compile-time error rather than a runtime leak.

## Design Checklist

1. **Count the legal states first.** If your struct has $N$ booleans, ask whether an `enum` with $K < 2^N$ variants captures the real domain.
2. **Attach data to the variant that owns it.** Avoid sentinel empty strings (`""`) or magic `-1` integers when a variant payload makes the presence mandatory.
3. **Validate at the boundary, trust inside.** Parse external input into refined types (`where`) once at the edge; let internal functions accept already-valid types.
4. **Use `linear` for obligations.** Whenever forgetting to finish a two-step workflow would corrupt state, make the intermediate token linear.
