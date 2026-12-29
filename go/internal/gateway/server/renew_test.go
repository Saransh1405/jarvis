package server

import (
	"encoding/json"
	"io"
	"log/slog"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"jarvis-go/internal/gateway/auth"
	"jarvis-go/internal/gateway/config"
	"jarvis-go/internal/gateway/users"
	"jarvis-go/internal/gateway/usersettings"

	"github.com/golang-jwt/jwt/v5"
)

func TestRenewSignIn(t *testing.T) {
	const secret = "test-secret-that-is-long-enough-for-this"
	const day = 24 * time.Hour
	t.Setenv("JWT_SECRET", secret)
	t.Setenv("GATEWAY_API_KEYS", "a-key")
	cfg, err := config.Load()
	if err != nil {
		t.Fatal(err)
	}
	s, err := New(cfg, slog.New(slog.NewTextHandler(io.Discard, nil)), nil, Options{
		Users: users.NewMemoryStore(), UserSettings: usersettings.NewMemoryStore(),
	})
	if err != nil {
		t.Fatal(err)
	}
	call := func(path, body, header, value string) (int, string) {
		req := httptest.NewRequest("POST", path, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		if header != "" {
			req.Header.Set(header, value)
		}
		w := httptest.NewRecorder()
		s.engine.ServeHTTP(w, req)
		var got struct {
			AccessToken string `json:"access_token"`
		}
		_ = json.Unmarshal(w.Body.Bytes(), &got)
		return w.Code, got.AccessToken
	}
	renew := func(token string) (int, *auth.Claims) {
		code, fresh := call("/api/v1/auth/renew", "", "Authorization", "Bearer "+token)
		if code != 200 {
			return code, nil
		}
		claims, err := auth.NewValidator(secret, cfg.JWTIssuer, cfg.JWTAudience).Validate(fresh)
		if err != nil {
			t.Fatal(err)
		}
		return code, claims
	}
	// A token issued, and a password given, this long ago. since < 0 is a token from before sign-ins were renewed.
	made := func(issued, since, lasts time.Duration, key string) string {
		now := time.Now()
		c := auth.Claims{UserID: "u1", Roles: []string{"user"}, RegisteredClaims: jwt.RegisteredClaims{
			Issuer: cfg.JWTIssuer, Audience: jwt.ClaimStrings{cfg.JWTAudience},
			IssuedAt: jwt.NewNumericDate(now.Add(-issued)), ExpiresAt: jwt.NewNumericDate(now.Add(lasts)),
		}}
		if since >= 0 {
			c.SignedInAt = jwt.NewNumericDate(now.Add(-since))
		}
		token, err := jwt.NewWithClaims(jwt.SigningMethodHS256, c).SignedString([]byte(key))
		if err != nil {
			t.Fatal(err)
		}
		return token
	}
	near := func(what string, at *jwt.NumericDate, want time.Duration) {
		t.Helper()
		if off := time.Until(at.Time) - want; off > time.Minute || off < -time.Minute {
			t.Fatalf("%s: %s off", what, off)
		}
	}

	code, token := call("/api/v1/auth/signup", `{"email":"a@example.com","password":"long-enough"}`, "", "")
	if code != 200 {
		t.Fatalf("signup: %d", code)
	}
	if code, c := renew(token); code != 200 || c.UserID == "" {
		t.Fatalf("a new sign-in: %d", code)
	} else {
		near("lasts a week", c.ExpiresAt, 7*day)
	}

	// Renewing keeps the user and the time the password was given.
	_, c := renew(made(day, 10*day, day, secret))
	if c.UserID != "u1" || !auth.HasRole(c, "user") {
		t.Fatalf("claims %+v", c)
	}
	near("password time", c.SignedInAt, -10*day)
	near("lasts a week", c.ExpiresAt, 7*day)

	// An older token counts from when it was issued.
	_, c = renew(made(10*time.Hour, -1, 14*time.Hour, secret))
	near("older token", c.SignedInAt, -10*time.Hour)

	// It never goes past 30 days after the password.
	_, c = renew(made(day, 28*day, day, secret))
	near("the last days", c.ExpiresAt, 2*day)

	for name, token := range map[string]string{
		"30 days are over": made(day, 31*day, day, secret),
		"expired":          made(8*day, 8*day, -day, secret),
		"wrong secret":     made(day, day, day, "another-secret-that-is-long-enough-too"),
	} {
		if code, _ := renew(token); code != 401 {
			t.Fatalf("%s: %d", name, code)
		}
	}
	if code, _ := call("/api/v1/auth/renew", "", "", ""); code != 401 {
		t.Fatalf("no sign-in: %d", code)
	}
	if code, _ := call("/api/v1/auth/renew", "", "X-API-Key", "a-key"); code != 401 {
		t.Fatalf("an API key is not a person: %d", code)
	}
}
