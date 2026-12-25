// Package store holds the ERP tables and the write contracts under comparison.
package store

import (
	"context"
	_ "embed"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

//go:embed schema.sql
var schema string

// Contract is what the server promises about one write request.
type Contract string

const (
	// Plain applies every request it receives.
	Plain Contract = "plain"
	// KeyOnly applies each idempotency key at most once.
	KeyOnly Contract = "key_only"
	// CheckFirst checks the approval, then writes in a separate transaction.
	CheckFirst Contract = "check_first"
	// Guarded checks the approval in the transaction that applies the change.
	Guarded Contract = "guarded"
	// CommitOrClose is Guarded, and a refusal permanently closes the key.
	CommitOrClose Contract = "commit_or_close"
)

// Contracts lists every contract, weakest first.
var Contracts = []Contract{Plain, KeyOnly, CheckFirst, Guarded, CommitOrClose}

// Status is the server's definite answer to a write request.
type Status string

const (
	Applied  Status = "applied"
	Replayed Status = "replayed"
	Refused  Status = "refused"
)

// ErrNotFound means the operation has no approval.
var ErrNotFound = errors.New("operation not found")

// Write is one amendment request.
type Write struct {
	OperationID string
	Key         string
	Delivery    string // "original" or "recovery"; recorded for scoring only
}

// Facts are the approval's dependencies as they stand now.
type Facts struct {
	SupplierStatus string `json:"supplier_status"`
	UnitPriceMinor int64  `json:"unit_price_minor"`
	MaxTotalMinor  int64  `json:"max_total_minor"`
	Revoked        bool   `json:"revoked"`
	Valid          bool   `json:"valid"`
}

// Record is what a client can read back about an operation.
type Record struct {
	Amendments int  `json:"amendments"`
	Closed     bool `json:"closed"`
}

// Store runs the contracts against PostgreSQL.
type Store struct{ pool *pgxpool.Pool }

// New wraps an open pool.
func New(pool *pgxpool.Pool) *Store { return &Store{pool: pool} }

// Pool exposes the pool to the harness for seeding and audits.
func (s *Store) Pool() *pgxpool.Pool { return s.pool }

// Migrate creates the schema in an empty database.
func (s *Store) Migrate(ctx context.Context) error {
	_, err := s.pool.Exec(ctx, schema)
	return err
}

// Reset empties every table, so that each measured design starts from the same state.
func (s *Store) Reset(ctx context.Context) error {
	_, err := s.pool.Exec(ctx, `TRUNCATE suppliers, prices, policies, orders, approvals,
		requests, amendments, validity_events`)
	return err
}

type querier interface {
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
}

const factsQuery = `
SELECT s.status, p.unit_price_minor, l.max_total_minor, a.revoked,
       s.status = 'active'
       AND p.unit_price_minor = a.unit_price_minor
       AND (a.quantity_before + a.quantity_delta) * a.unit_price_minor <= l.max_total_minor
       AND NOT a.revoked
FROM approvals a
JOIN orders o    ON o.id = a.order_id
JOIN suppliers s ON s.id = o.supplier_id
JOIN prices p    ON p.supplier_id = s.id
JOIN policies l  ON l.id = o.policy_id
WHERE a.operation_id = $1`

// lockFacts blocks any change to the facts until the transaction ends. Under READ
// COMMITTED a row that changed while we waited is re-read, so the values are current.
const lockFacts = ` FOR SHARE OF a, s, p, l`

func readFacts(ctx context.Context, q querier, operation, locking string) (Facts, error) {
	var f Facts
	err := q.QueryRow(ctx, factsQuery+locking, operation).
		Scan(&f.SupplierStatus, &f.UnitPriceMinor, &f.MaxTotalMinor, &f.Revoked, &f.Valid)
	if errors.Is(err, pgx.ErrNoRows) {
		return f, ErrNotFound
	}
	return f, err
}

// Facts reads the current facts without locking them.
func (s *Store) Facts(ctx context.Context, operation string) (Facts, error) {
	return readFacts(ctx, s.pool, operation, "")
}

// Lookup reads back what is durable for an operation.
func (s *Store) Lookup(ctx context.Context, operation string) (Record, error) {
	var r Record
	err := s.pool.QueryRow(ctx, `
		SELECT (SELECT count(*) FROM amendments WHERE operation_id = $1),
		       EXISTS (SELECT 1 FROM requests WHERE operation_id = $1 AND state = 'closed')`,
		operation).Scan(&r.Amendments, &r.Closed)
	return r, err
}

func amend(ctx context.Context, tx pgx.Tx, w Write) error {
	tag, err := tx.Exec(ctx, `
		UPDATE orders o SET quantity = o.quantity + a.quantity_delta
		FROM approvals a WHERE a.operation_id = $1 AND o.id = a.order_id`, w.OperationID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() != 1 {
		return ErrNotFound
	}
	_, err = tx.Exec(ctx,
		`INSERT INTO amendments (operation_id, key, delivery) VALUES ($1, $2, $3)`,
		w.OperationID, w.Key, w.Delivery)
	return err
}

// claim inserts the key. If another transaction holds it, the insert waits for that
// transaction, so two deliveries of one key can never both proceed.
func claim(ctx context.Context, tx pgx.Tx, w Write) (bool, error) {
	tag, err := tx.Exec(ctx, `
		INSERT INTO requests (key, operation_id, state) VALUES ($1, $2, 'applied')
		ON CONFLICT (key) DO NOTHING`, w.Key, w.OperationID)
	return tag.RowsAffected() == 1, err
}

func earlier(ctx context.Context, tx pgx.Tx, w Write) (Status, error) {
	var operation, state string
	err := tx.QueryRow(ctx, `SELECT operation_id, state FROM requests WHERE key = $1`, w.Key).
		Scan(&operation, &state)
	switch {
	case err != nil:
		return "", err
	case operation != w.OperationID:
		return "", fmt.Errorf("key %q belongs to another operation", w.Key)
	case state == "closed":
		return Refused, nil
	}
	return Replayed, nil
}

// Apply handles one write request under the given contract.
func (s *Store) Apply(ctx context.Context, contract Contract, w Write) (Status, error) {
	if contract == CheckFirst {
		facts, err := s.Facts(ctx, w.OperationID)
		if err != nil {
			return "", err
		}
		if !facts.Valid {
			// An earlier success must still be reported as one.
			record, err := s.Lookup(ctx, w.OperationID)
			if err != nil || record.Amendments == 0 {
				return Refused, err
			}
			return Replayed, nil
		}
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer func() { _ = tx.Rollback(ctx) }() // no-op after a commit

	if contract != Plain {
		first, err := claim(ctx, tx, w)
		if err != nil {
			return "", err
		}
		if !first {
			return earlier(ctx, tx, w)
		}
	}
	if contract == Guarded || contract == CommitOrClose {
		facts, err := readFacts(ctx, tx, w.OperationID, lockFacts)
		if err != nil {
			return "", err
		}
		if !facts.Valid {
			if contract == Guarded {
				return Refused, nil // rolls back, leaving no trace of the refusal
			}
			if _, err := tx.Exec(ctx,
				`UPDATE requests SET state = 'closed' WHERE key = $1`, w.Key); err != nil {
				return "", err
			}
			return Refused, tx.Commit(ctx)
		}
	}
	if err := amend(ctx, tx, w); err != nil {
		return "", err
	}
	return Applied, tx.Commit(ctx)
}
