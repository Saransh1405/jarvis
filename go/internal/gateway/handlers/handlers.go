package handlers

import (
	"jarvis-go/internal/db/redis"
	"jarvis-go/internal/gateway/auth"
	"jarvis-go/internal/gateway/config"
	"jarvis-go/internal/gateway/proxy"
	"jarvis-go/internal/gateway/users"
	"jarvis-go/internal/gateway/usersettings"

	"log/slog"
	"net/http"
	"net/url"
	"time"

	"github.com/gin-gonic/gin"
)

func RegisterRoutes(
	engine *gin.Engine,
	cfg *config.Config,
	redisClient *redis.Client,
	validator *auth.Validator,
	userStore users.Store,
	settingsStore usersettings.Store,
) {
	health := &HealthHandler{}
	ready := &ReadyHandler{Redis: redisClient}
	authHandler := NewAuthHandler(cfg, validator, userStore, settingsStore)
	settingsHandler := NewSettingsHandler(settingsStore)
	chatProxy := proxy.NewClient(cfg.PythonAPIURL)

	engine.GET("/health", health.Live)
	engine.GET("/live", health.Live)
	engine.GET("/ready", ready.Ready)

	api := engine.Group("/api/v1")
	{
		api.POST("/auth/signup", authHandler.Signup)
		api.POST("/auth/login", authHandler.Login)
		api.POST("/auth/renew", authHandler.Renew)
		api.GET("/me/settings", settingsHandler.Get)
		api.PATCH("/me/settings", settingsHandler.Patch)

		api.GET("/status", func(c *gin.Context) {
			c.JSON(200, gin.H{
				"service": cfg.ServiceName,
				"status":  "ok",
			})
		})

		api.POST("/chat", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/chat")
		})
		api.POST("/chat/stream", func(c *gin.Context) {
			chatProxy.ForwardStream(c, "/api/v1/chat/stream")
		})
		api.POST("/actions/:id/approve", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/actions/"+c.Param("id")+"/approve")
		})
		api.POST("/actions/:id/reject", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/actions/"+c.Param("id")+"/reject")
		})
		api.GET("/notifications", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/notifications")
		})
		api.GET("/memories", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories")
		})
		api.GET("/memories/export", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories/export")
		})
		api.POST("/memories/import/read", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories/import/read")
		})
		api.POST("/memories/import", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories/import")
		})
		api.PATCH("/memories/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories/"+c.Param("id"))
		})
		api.DELETE("/memories/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories/"+c.Param("id"))
		})
		api.DELETE("/memories", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/memories")
		})
		api.GET("/conversations", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/conversations")
		})
		api.GET("/conversations/:id/messages", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/conversations/"+c.Param("id")+"/messages")
		})

		// Group chats. What is said in them goes through /chat/stream and /conversations/:id/messages.
		api.GET("/groups", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/groups")
		})
		api.POST("/groups", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/groups")
		})
		api.PATCH("/groups/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/groups/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/groups/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/groups/"+url.PathEscape(c.Param("id")))
		})

		// Only the records, and what is said into the message box. Other contents go straight between the browser and storage.
		api.GET("/files", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files")
		})
		api.POST("/files", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files")
		})
		api.POST("/files/spoken", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files/spoken")
		})
		api.POST("/files/:id/done", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files/"+url.PathEscape(c.Param("id"))+"/done")
		})
		api.PUT("/files/:id/pin", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files/"+url.PathEscape(c.Param("id"))+"/pin")
		})
		api.GET("/files/:id/link", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files/"+url.PathEscape(c.Param("id"))+"/link")
		})
		api.DELETE("/files/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/files/"+url.PathEscape(c.Param("id")))
		})

		api.GET("/reports", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports")
		})
		api.GET("/reports/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/reports/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id")))
		})
		api.PUT("/reports/:id/share", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id"))+"/share")
		})
		api.POST("/reports/:id/refresh", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id"))+"/refresh")
		})
		api.POST("/reports/:id/press", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id"))+"/press")
		})
		api.POST("/reports/:id/comments", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id"))+"/comments")
		})
		api.DELETE("/reports/:id/comments/:comment", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reports/"+url.PathEscape(c.Param("id"))+"/comments/"+url.PathEscape(c.Param("comment")))
		})
		// Public: whoever has the link. Its key is in the body, so it is in no log.
		api.POST(config.SharedReportPath[len("/api/v1"):], func(c *gin.Context) {
			chatProxy.Forward(c, config.SharedReportPath)
		})

		api.GET("/usage", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/usage")
		})
		api.GET("/reminders", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/reminders")
		})

		api.POST("/tasks", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks")
		})
		api.GET("/tasks", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks")
		})
		api.GET("/tasks/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks/"+c.Param("id"))
		})
		api.GET("/tasks/:id/stream", func(c *gin.Context) {
			chatProxy.ForwardStream(c, "/api/v1/tasks/"+c.Param("id")+"/stream")
		})
		api.PUT("/tasks/:id/pin", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks/"+url.PathEscape(c.Param("id"))+"/pin")
		})
		api.POST("/tasks/:id/cancel", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks/"+c.Param("id")+"/cancel")
		})
		api.POST("/tasks/:id/retry", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks/"+c.Param("id")+"/retry")
		})

		api.POST("/tasks/:id/notes", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/tasks/"+url.PathEscape(c.Param("id"))+"/notes")
		})

		api.GET("/suggestions", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/suggestions")
		})
		api.POST("/suggestions/:id/accept", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/suggestions/"+url.PathEscape(c.Param("id"))+"/accept")
		})
		api.POST("/suggestions/:id/dismiss", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/suggestions/"+url.PathEscape(c.Param("id"))+"/dismiss")
		})

		api.GET("/bots", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots")
		})
		api.POST("/bots", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots")
		})
		api.GET("/bots/templates", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/templates")
		})
		api.POST("/bots/templates/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/templates/"+url.PathEscape(c.Param("id")))
		})
		api.POST("/bots/draft", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/draft")
		})
		api.POST("/bots/build", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/build")
		})
		api.PATCH("/bots/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/bots/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/bots/"+url.PathEscape(c.Param("id")))
		})

		api.GET("/browser", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/browser")
		})
		api.POST("/browser/control", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/browser/control")
		})
		api.POST("/browser/open", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/browser/open")
		})
		api.DELETE("/browser/logins", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/browser/logins")
		})
		api.GET("/vault", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/vault")
		})
		api.POST("/vault", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/vault")
		})
		api.POST("/vault/import", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/vault/import")
		})
		api.POST("/vault/delete", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/vault/delete")
		})
		api.PUT("/vault/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/vault/"+url.PathEscape(c.Param("id")))
		})
		api.GET("/findings", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/findings")
		})
		api.DELETE("/findings/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/findings/"+url.PathEscape(c.Param("id")))
		})

		api.GET("/skills", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills")
		})
		api.POST("/skills/days-off", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/days-off")
		})
		api.POST("/skills", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills")
		})
		api.PATCH("/skills/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/skills/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/"+url.PathEscape(c.Param("id")))
		})
		api.POST("/skills/:id/improve", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/"+url.PathEscape(c.Param("id"))+"/improve")
		})
		api.POST("/skills/:id/address", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/"+url.PathEscape(c.Param("id"))+"/address")
		})
		// Public: the address itself is the secret, and the Python service checks it.
		api.POST("/hooks/:key", receiveHook(chatProxy))
		// Public: GitHub signs the body and the Python service checks that signature.
		api.POST("/apps/github/webhook", githubWebhook(chatProxy))
		api.POST("/skills/:id/run", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/skills/"+url.PathEscape(c.Param("id"))+"/run")
		})

		api.GET("/model-keys", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/model-keys")
		})
		api.POST("/model-keys/models", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/model-keys/models")
		})
		api.POST("/model-keys/active", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/model-keys/active")
		})
		api.PUT("/model-keys/:provider", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/model-keys/"+url.PathEscape(c.Param("provider")))
		})
		api.DELETE("/model-keys/:provider", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/model-keys/"+url.PathEscape(c.Param("provider")))
		})

		api.GET("/billing", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/billing")
		})
		api.POST("/billing/checkout", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/billing/checkout")
		})
		api.POST("/billing/confirm", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/billing/confirm")
		})
		api.POST("/billing/cancel", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/billing/cancel")
		})
		// Public: Razorpay signs the body and the Python service checks that signature.
		api.POST("/billing/webhook", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/billing/webhook")
		})

		api.GET("/connections/google", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google")
		})
		api.POST("/connections/google/start", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google/start")
		})
		api.POST("/connections/google/finish", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google/finish")
		})
		api.DELETE("/connections/google", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google")
		})

		api.GET("/connections/google-files", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files")
		})
		api.POST("/connections/google-files/start", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files/start")
		})
		api.POST("/connections/google-files/finish", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files/finish")
		})
		api.PATCH("/connections/google-files/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/connections/google-files/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/connections/google-files", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/google-files")
		})

		api.GET("/connections/apps", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/apps")
		})
		api.POST("/connections/apps/:id/start", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/apps/"+c.Param("id")+"/start")
		})
		api.POST("/connections/apps/:id/finish", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/apps/"+c.Param("id")+"/finish")
		})
		api.DELETE("/connections/apps/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/apps/"+c.Param("id"))
		})

		api.GET("/connections/own-apps", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps")
		})
		api.POST("/connections/own-apps", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps")
		})
		api.POST("/connections/own-apps/:id/start", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps/"+url.PathEscape(c.Param("id"))+"/start")
		})
		api.POST("/connections/own-apps/:id/finish", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps/"+url.PathEscape(c.Param("id"))+"/finish")
		})
		api.POST("/connections/own-apps/:id/refresh", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps/"+url.PathEscape(c.Param("id"))+"/refresh")
		})
		api.PUT("/connections/own-apps/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps/"+url.PathEscape(c.Param("id")))
		})
		api.DELETE("/connections/own-apps/:id", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/connections/own-apps/"+url.PathEscape(c.Param("id")))
		})

		api.POST("/channels/telegram/link", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/channels/telegram/link")
		})
		api.GET("/channels/telegram", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/channels/telegram")
		})
		api.DELETE("/channels/telegram", func(c *gin.Context) {
			chatProxy.Forward(c, "/api/v1/channels/telegram")
		})
	}

	telegram := &TelegramHandler{
		Secret:        cfg.TelegramWebhookSecret,
		InternalToken: cfg.InternalAPIToken,
		PythonAPIURL:  cfg.PythonAPIURL,
		Redis:         redisClient,
		HTTP:          &http.Client{Timeout: 2 * time.Minute},
		Logger:        slog.Default(),
	}
	engine.POST("/api/v1/channels/telegram/webhook", telegram.Webhook)
}
