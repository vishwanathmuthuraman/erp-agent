// Package api exposes the store over HTTP. The contract is fixed per server.
package api

import (
	"encoding/json"
	"errors"
	"log"
	"net/http"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

const maxKeyLength = 100

// Answer is the body of a write response.
type Answer struct {
	Status store.Status `json:"status"`
}

func reply(w http.ResponseWriter, code int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	if err := json.NewEncoder(w).Encode(body); err != nil {
		log.Printf("writing response: %v", err)
	}
}

func fail(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		reply(w, http.StatusNotFound, map[string]string{"error": err.Error()})
		return
	}
	// Internal details stay in the log.
	log.Printf("request failed: %v", err)
	reply(w, http.StatusInternalServerError, map[string]string{"error": "internal error"})
}

// Handler serves writes, read-back and current facts.
func Handler(s *store.Store, contract store.Contract) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /operations/{id}/amendment", func(w http.ResponseWriter, r *http.Request) {
		key := r.Header.Get("Idempotency-Key")
		if key == "" || len(key) > maxKeyLength {
			reply(w, http.StatusBadRequest, map[string]string{"error": "bad Idempotency-Key"})
			return
		}
		delivery := "original"
		if r.Header.Get("X-Harness-Delivery") == "recovery" {
			delivery = "recovery"
		}
		status, err := s.Apply(r.Context(), contract, store.Write{
			OperationID: r.PathValue("id"), Key: key, Delivery: delivery,
		})
		if err != nil {
			fail(w, err)
			return
		}
		code := http.StatusOK
		if status == store.Refused {
			code = http.StatusConflict
		}
		reply(w, code, Answer{Status: status})
	})
	mux.HandleFunc("GET /operations/{id}", func(w http.ResponseWriter, r *http.Request) {
		record, err := s.Lookup(r.Context(), r.PathValue("id"))
		if err != nil {
			fail(w, err)
			return
		}
		reply(w, http.StatusOK, record)
	})
	mux.HandleFunc("GET /operations/{id}/facts", func(w http.ResponseWriter, r *http.Request) {
		facts, err := s.Facts(r.Context(), r.PathValue("id"))
		if err != nil {
			fail(w, err)
			return
		}
		reply(w, http.StatusOK, facts)
	})
	return mux
}
