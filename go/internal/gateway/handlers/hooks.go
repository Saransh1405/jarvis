package handlers

import (
	"net/http"

	"jarvis-go/internal/gateway/proxy"

	"github.com/gin-gonic/gin"
)

// Names other apps give the id of a call, so the same one sent twice counts once.
var deliveryHeaders = []string{
	"Idempotency-Key", "Webhook-Id", "Svix-Id", "X-Webhook-Id", "X-Shopify-Webhook-Id", "X-GitHub-Delivery", "Request-Id",
}

// receiveHook passes a call to a routine's private address on. The key moves to a header, so no log further on has it.
func receiveHook(p *proxy.Client) gin.HandlerFunc {
	return func(c *gin.Context) {
		headers := http.Header{}
		headers.Set("X-Hook-Key", c.Param("key"))
		for _, name := range deliveryHeaders {
			if id := c.GetHeader(name); id != "" {
				headers.Set("X-Delivery-ID", id)
				break
			}
		}
		c.Request.URL.RawQuery = ""
		p.ForwardWith(c, "/api/v1/hooks", headers)
	}
}

// githubWebhook passes on what our GitHub App is told, with the headers that say what it is and prove who sent it.
func githubWebhook(p *proxy.Client) gin.HandlerFunc {
	return func(c *gin.Context) {
		headers := http.Header{}
		for _, name := range []string{"X-GitHub-Event", "X-Hub-Signature-256"} {
			headers.Set(name, c.GetHeader(name))
		}
		c.Request.URL.RawQuery = ""
		p.ForwardWith(c, "/api/v1/apps/github/webhook", headers)
	}
}
