# Commit-contract service (Go and PostgreSQL)

Six ways to handle an approved write that may be retried, tested with real transactions, connections and races.

| Contract | What the server does |
|---|---|
| `plain` | Applies every request. |
| `key_only` | Applies each idempotency key once. |
| `check_first` | Checks the approval, then writes in a separate transaction. |
| `guarded` | Checks the approval inside the transaction that writes. |
| `commit_or_close` | As `guarded`, and a refusal permanently closes the key. |

The sixth design is `key_only` with a client that looks the write up and re-reads the facts before it resends.

```sh
go test -race ./...
go run ./cmd/commitgate -n 1000 -out ../results/commit-contract
```

You need the PostgreSQL server programs (16 or later). Set `PG_BIN` if they are not found. Tests and experiments start a private server in a temporary directory, listening only on a local socket, and remove it afterwards. They never touch an existing database.

| Path | Contents |
|---|---|
| `internal/store` | Schema and the five contracts. Start with `store.go`. |
| `internal/api` | HTTP interface. |
| `internal/fault` | Loses replies, loses requests, or delivers them late. |
| `internal/recovery` | The two client strategies. |
| `internal/experiment` | Schedule, trials, audit and latency. |
| `internal/pgtemp` | The private PostgreSQL server. |

**Scoring.** The audit compares the commit timestamps that PostgreSQL records for effects and for fact changes. It adds no lock or statement to the write path, so it cannot hide the races it looks for.

**Not for production.** There is no authentication, and the `X-Harness-*` headers exist only for the experiment. See the [results](../results/commit-contract/README.md) and their limits.
