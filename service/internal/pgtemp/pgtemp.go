// Package pgtemp starts a throwaway PostgreSQL cluster that touches nothing else.
package pgtemp

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Cluster is a private server that listens only on a socket in its own directory.
type Cluster struct {
	Pool    *pgxpool.Pool
	Version string
	bin     string
	dir     string
}

func binaries() (string, error) {
	if dir := os.Getenv("PG_BIN"); dir != "" {
		return dir, nil
	}
	if path, err := exec.LookPath("initdb"); err == nil {
		return filepath.Dir(path), nil
	}
	var found []string
	for _, pattern := range []string{
		"/usr/lib/postgresql/*/bin/initdb", "/opt/homebrew/opt/postgresql@*/bin/initdb",
	} {
		matches, _ := filepath.Glob(pattern)
		found = append(found, matches...)
	}
	if len(found) == 0 {
		return "", errors.New("PostgreSQL server binaries not found; set PG_BIN")
	}
	return filepath.Dir(slices.Max(found)), nil
}

func run(name string, args ...string) error {
	if out, err := exec.Command(name, args...).CombinedOutput(); err != nil {
		return fmt.Errorf("%s: %w\n%s", filepath.Base(name), err, out)
	}
	return nil
}

// Start creates and starts a cluster. Commit timestamps are on, because the audit
// orders effects against fact changes by them; durability settings keep their defaults.
func Start(ctx context.Context, connections int) (*Cluster, error) {
	bin, err := binaries()
	if err != nil {
		return nil, err
	}
	// Socket paths are limited to about 100 bytes, so avoid long temporary roots.
	dir, err := os.MkdirTemp("/tmp", "rh-pg-")
	if err != nil {
		return nil, err
	}
	c := &Cluster{bin: bin, dir: dir}
	data := filepath.Join(dir, "data")
	if err := run(filepath.Join(bin, "initdb"), "-D", data, "-U", "postgres", "-A", "trust",
		"--locale=C", "-E", "UTF8"); err != nil {
		return nil, errors.Join(err, c.Stop())
	}
	options := fmt.Sprintf("-c listen_addresses='' -c unix_socket_directories='%s' "+
		"-c track_commit_timestamp=on -c max_connections=%d", dir, connections+10)
	if err := run(filepath.Join(bin, "pg_ctl"), "-D", data, "-w", "-l",
		filepath.Join(dir, "log"), "-o", options, "start"); err != nil {
		return nil, errors.Join(err, c.Stop())
	}
	url := fmt.Sprintf("host=%s user=postgres dbname=postgres pool_max_conns=%d", dir, connections)
	if c.Pool, err = pgxpool.New(ctx, url); err != nil {
		return nil, errors.Join(err, c.Stop())
	}
	if err := c.Pool.QueryRow(ctx, "SHOW server_version").Scan(&c.Version); err != nil {
		return nil, errors.Join(err, c.Stop())
	}
	c.Version, _, _ = strings.Cut(c.Version, " ")
	return c, nil
}

// Stop shuts the server down and deletes its files.
func (c *Cluster) Stop() error {
	if c.Pool != nil {
		c.Pool.Close()
	}
	data := filepath.Join(c.dir, "data")
	var err error
	if _, missing := os.Stat(filepath.Join(data, "postmaster.pid")); missing == nil {
		err = run(filepath.Join(c.bin, "pg_ctl"), "-D", data, "-w", "-m", "immediate", "stop")
	}
	return errors.Join(err, os.RemoveAll(c.dir))
}
