# Synthetic interview answers

Choose the answer that matches the displayed question. The application generates the actual prompts. These samples are demonstration inputs, separate from the frozen evaluation datasets.

## Python generators

A Python generator resumes from its last yield and preserves local state between iterations. For a large export, I would yield one row at a time so the caller can consume results without building a full list. I would test partial iteration, exhaustion, and the empty input case.

## Django related objects

I would use select_related for singular relationships such as a foreign key, where a SQL join can load the related row. For a collection, I would use prefetch_related to fetch the related rows separately and attach them in Python. I would assert the query count on a list response and check how larger batches affect memory.

## SQL isolation

I would use a transaction to read and write the reservation together. Under serializable isolation, PostgreSQL can reject a conflicting transaction with a serialization failure. I would retry the entire transaction with a bounded retry policy, and keep external side effects outside the retried transaction.

## REST idempotency

I would accept an idempotency key scoped to the caller and operation, store a request fingerprint and result in a transaction, and return that result on a matching retry. I would reject reuse with a different payload and test two concurrent requests with the same key.
