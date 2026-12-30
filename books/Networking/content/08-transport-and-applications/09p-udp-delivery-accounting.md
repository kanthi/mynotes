# Where Did the UDP Records Go?

A sensor reports six measurements. The receiver logs six successful reads before the dashboard refreshes. Is the report complete? Here are the IDs in arrival order, all from one sender and one run.

| Read | ID | New information |
| ---: | ---: | --- |
| 1 | 100 | First expected record |
| 2 | 102 | A gap opens at 101 |
| 3 | 102 | A second copy consumes a read |
| 4 | 101 | The gap closes |
| 5 | 104 | A gap opens at 103 |
| 6 | 105 | The reporting interval closes with 103 outstanding |
| 7 | 103 | The late arrival completes the set |

At the first deadline, five of six expected IDs have arrived. After the seventh read, every ID has arrived. Both answers are useful. A live display cares about its deadline, while an archive might still accept the correction.

## Decide what the counter measures

UDP supplies no record sequence field. This example puts a two-byte ID in the application payload. The sender has separately confirmed the expected set, 100 through 105 inclusive. A receiver inferring the set from the smallest and largest IDs it sees would miss losses at either end. If it heard nothing at all, it would have no denominator.

Count within one sender and run. If a device restarts at zero, include a run identifier or reset state at a known boundary. If IDs wrap, restrict comparisons to a range shorter than half the sequence space. For example, a sixteen-bit ID of 0 follows 65535 by one step. A distance of 32768 has no unique direction under [serial number arithmetic](https://www.rfc-editor.org/rfc/rfc1982.html#section-3.2).

For the first six reads, assuming all IDs belong to the expected set, compute three separate quantities.

- **Extra copies** equal total reads minus distinct IDs, or 6 − 5 = 1.
- **Missing at the cutoff** is the expected set minus the observed set, here just 103.
- **On-time coverage** is the number of distinct expected IDs present divided by the expected count, or 5/6. A duplicate never improves coverage.

A gap is provisional. Record the cutoff with the metric so another reader can reproduce it. [RFC 4737](https://www.rfc-editor.org/rfc/rfc4737.html) defines packet reordering metrics for more formal measurements. The simple coverage calculation here measures an application requirement.

## Locate the first disagreement

Suppose the worker reports only 100, 102 and 101. Compare records at adjacent observation points, keeping the same run, interval and ID definition.

| Evidence | What to check next |
| --- | --- |
| The sender planned 103 but never attempted it | Inspect the producer and its scheduling deadline. |
| A send succeeded but no corresponding receive is logged | Compare both endpoint captures, capture drops and receiver socket counters. A successful send alone cannot locate the loss. |
| The receive log contains 103 but the queue log records a refusal | Inspect admission policy, capacity and worker service time. |
| The worker finished 103 after the dashboard closed | Compare completion and reporting deadlines before counting a missing result. |

An endpoint capture can include traffic the application never reads. Conversely, a capture process can drop observations. With [UDP segmentation or receive aggregation](09m-udp-batching-mmsg-gso-gro.md), even the number of buffers can differ across observation points. Compare decoded application IDs whenever possible.

## Make the diagnosis falsifiable

Predict what would happen if you increased only the application queue. A queue refusal can disappear while the receive trace stays identical. An ID missing from the socket log cannot be recovered by making that downstream queue larger. Repeat the experiment in [Lab 72](../09-lab-workbook/72-udp-delivery-accounting.md).

For a harder case, remove both copies of 102 and add two more copies of 105 before the cutoff. The number of reads stays at six. Four distinct IDs remain, so coverage falls to 4/6. A dashboard based only on receive rate would miss the regression. See the [UDP usage guidelines on reliability](https://www.rfc-editor.org/rfc/rfc8085.html#section-3.3) for the responsibilities of a UDP application.
