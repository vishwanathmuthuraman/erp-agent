// Command commitgate runs the commit-contract experiment on a private PostgreSQL
// cluster and writes raw trials, counts and latency to a results directory.
package main

import (
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"time"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/experiment"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/pgtemp"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

func writeJSON(path string, value any) error {
	data, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(data, '\n'), 0o644)
}

func writeTrials(path string, trials []experiment.Trial) (err error) {
	file, err := os.Create(path)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, file.Close()) }()
	compressed := gzip.NewWriter(file)
	encoder := json.NewEncoder(compressed)
	for _, trial := range trials {
		if err := encoder.Encode(trial); err != nil {
			return err
		}
	}
	return compressed.Close()
}

func run(ctx context.Context) (err error) {
	out := flag.String("out", "", "results directory (required)")
	perCell := flag.Int("n", 500, "trials per fault and change class, for each arm")
	seed := flag.Uint64("seed", 20261225, "schedule seed")
	workers := flag.Int("workers", 32, "concurrent trials")
	rounds := flag.Int("latency-rounds", 5, "latency rounds; 0 skips latency")
	flag.Parse()
	if *out == "" || *perCell < 1 || *workers < 1 {
		return errors.New("-out is required; -n and -workers must be positive")
	}
	if err := os.MkdirAll(*out, 0o755); err != nil {
		return err
	}

	cluster, err := pgtemp.Start(ctx, 2**workers)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, cluster.Stop()) }()
	s := store.New(cluster.Pool)
	if err := s.Migrate(ctx); err != nil {
		return err
	}

	plans := experiment.Plans(*seed, *perCell)
	var trials []experiment.Trial
	var totals []experiment.Totals
	for _, arm := range experiment.Arms {
		began := time.Now()
		result, err := experiment.RunArm(ctx, s, arm, plans, *workers)
		if err != nil {
			return fmt.Errorf("%s/%s: %w", arm.Contract, arm.Strategy, err)
		}
		total := experiment.Summarise(arm, result)
		log.Printf("%.1fs %+v", time.Since(began).Seconds(), total)
		trials, totals = append(trials, result...), append(totals, total)
	}
	if err := errors.Join(
		writeTrials(filepath.Join(*out, "trials.jsonl.gz"), trials),
		writeJSON(filepath.Join(*out, "summary.json"), totals),
	); err != nil {
		return err
	}

	if *rounds > 0 {
		if err := s.Reset(ctx); err != nil {
			return err
		}
		latency, err := experiment.MeasureLatency(ctx, s, *seed, *rounds)
		if err != nil {
			return err
		}
		if err := writeJSON(filepath.Join(*out, "latency.json"), latency); err != nil {
			return err
		}
	}
	return writeJSON(filepath.Join(*out, "manifest.json"), map[string]any{
		"seed": *seed, "trials_per_cell": *perCell, "workers": *workers,
		"postgresql": cluster.Version, "go": runtime.Version(),
		"platform": runtime.GOOS + "/" + runtime.GOARCH, "cpus": runtime.NumCPU(),
		"created_at": time.Now().UTC().Format(time.RFC3339),
	})
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	if err := run(ctx); err != nil {
		log.Fatal(err)
	}
}
