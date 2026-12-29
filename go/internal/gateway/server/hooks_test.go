package server

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"jarvis-go/internal/gateway/audit"
	"jarvis-go/internal/gateway/config"
	"jarvis-go/internal/gateway/users"
	"jarvis-go/internal/gateway/usersettings"
)

type recorder struct{ paths []string }

func (r *recorder) Record(_ context.Context, e audit.Entry) { r.paths = append(r.paths, e.Path) }

func TestPrivateAddress(t *testing.T) {
	var got *http.Request
	var body string
	python := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		got, body = r, string(b)
		w.WriteHeader(http.StatusAccepted)
	}))
	defer python.Close()

	t.Setenv("PYTHON_API_URL", python.URL)
	t.Setenv("JWT_SECRET", "test-secret-that-is-long-enough-for-this")
	cfg, err := config.Load()
	if err != nil {
		t.Fatal(err)
	}
	cfg.PythonAPIURL = python.URL
	var logs bytes.Buffer
	rec := &recorder{}
	s, err := New(cfg, slog.New(slog.NewTextHandler(&logs, nil)), nil, Options{
		AuditRecorder: rec, Users: users.NewMemoryStore(), UserSettings: usersettings.NewMemoryStore(),
	})
	if err != nil {
		t.Fatal(err)
	}
	call := func(method, path string, headers map[string]string) int {
		req := httptest.NewRequest(method, path, strings.NewReader("a=1"))
		for k, v := range headers {
			req.Header.Set(k, v)
		}
		w := httptest.NewRecorder()
		s.engine.ServeHTTP(w, req)
		return w.Code
	}

	// No sign-in, any content type, and the caller can't choose the key or the user.
	code := call("POST", "/api/v1/hooks/SECRETKEY?token=SECRETQUERY", map[string]string{
		"Content-Type": "application/x-www-form-urlencoded", "X-Hook-Key": "other", "X-User-ID": "victim", "Webhook-Id": "d1",
	})
	if code != http.StatusAccepted || got.URL.String() != "/api/v1/hooks" || body != "a=1" {
		t.Fatalf("got %d %s %q", code, got.URL, body)
	}
	if got.Header.Get("X-Hook-Key") != "SECRETKEY" || got.Header.Get("X-Delivery-ID") != "d1" || got.Header.Get("X-User-ID") != "" {
		t.Fatalf("headers %v", got.Header)
	}
	if code := call("POST", "/api/v1/hooks/SECRETKEY", nil); code != http.StatusAccepted {
		t.Fatalf("without a content type: %d", code)
	}
	if strings.Contains(logs.String()+strings.Join(rec.paths, " "), "SECRET") {
		t.Fatalf("the key was logged: %s", logs.String())
	}
	// GitHub signs its calls instead of signing in.
	code = call("POST", "/api/v1/apps/github/webhook?x=1", map[string]string{
		"Content-Type": "application/json", "X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=ab", "X-User-ID": "victim",
	})
	if code != http.StatusAccepted || got.URL.String() != "/api/v1/apps/github/webhook" || body != "a=1" {
		t.Fatalf("github: %d %s %q", code, got.URL, body)
	}
	if got.Header.Get("X-GitHub-Event") != "issues" || got.Header.Get("X-Hub-Signature-256") != "sha256=ab" || got.Header.Get("X-User-ID") != "" {
		t.Fatalf("github headers %v", got.Header)
	}
	// A shared report opens without signing in, and only that.
	code = call("POST", "/api/v1/shared-report", map[string]string{"Content-Type": "application/json", "X-User-ID": "victim"})
	if code != http.StatusAccepted || got.URL.String() != "/api/v1/shared-report" || got.Header.Get("X-User-ID") != "" {
		t.Fatalf("shared report: %d %s %v", code, got.URL, got.Header)
	}
	if code := call("GET", "/api/v1/reports/x", nil); code != http.StatusUnauthorized {
		t.Fatalf("report without sign-in: %d", code)
	}
	// Everything else still needs a sign-in.
	if code := call("POST", "/api/v1/skills/x/address", map[string]string{"Content-Type": "application/json"}); code != http.StatusUnauthorized {
		t.Fatalf("address without sign-in: %d", code)
	}
}
