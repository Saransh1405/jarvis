import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  deleteModelKey,
  fetchModelKeys,
  listModels,
  saveModelKey,
  switchModel,
  type ModelKeys,
  type ModelProvider,
} from "../lib/api";
import { useLoad, useToast } from "../lib/hooks";
import { Chip, ErrorNote, Loading, Toast } from "../components/ui";

const PROVIDERS: Record<ModelProvider, { name: string; keys: string }> = {
  openai: { name: "OpenAI", keys: "https://platform.openai.com/api-keys" },
  anthropic: { name: "Anthropic (Claude)", keys: "https://platform.claude.com/settings/keys" },
  gemini: { name: "Google Gemini", keys: "https://aistudio.google.com/apikey" },
  openrouter: { name: "OpenRouter", keys: "https://openrouter.ai/settings/keys" },
};

export default function Models() {
  const { data, setData, error, loading, reload } = useLoad(fetchModelKeys);
  const { toast, show } = useToast();
  const [provider, setProvider] = useState<ModelProvider>("openai");
  const [key, setKey] = useState("");
  const [model, setModel] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [busy, setBusy] = useState<"" | "check" | "save" | "row">("");
  const [formError, setFormError] = useState("");
  const [removing, setRemoving] = useState<ModelProvider | null>(null);
  const form = useRef<HTMLFormElement>(null);

  const saved = data?.keys.find((k) => k.provider === provider);
  const hasKey = !!key.trim() || !!saved;

  function pick(next: ModelProvider, currentModel = "") {
    setProvider(next);
    setKey("");
    setModel(currentModel);
    setModels([]);
    setFormError("");
  }

  async function check() {
    setBusy("check");
    setFormError("");
    try {
      const found = (await listModels(provider, key)).models;
      setModels(found);
      if (!found.length) setFormError("No chat models came back. You can still type a model name.");
    } catch (e) {
      setModels([]);
      setFormError(e instanceof Error ? e.message : "Couldn’t check that key.");
    } finally {
      setBusy("");
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy("save");
    setFormError("");
    try {
      setData(await saveModelKey(provider, model, key));
      setKey("");
      show(`Saved. I’m now using ${model.trim()}.`);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Couldn’t save that key.");
    } finally {
      setBusy("");
    }
  }

  async function change(run: () => Promise<ModelKeys>, done: string) {
    setBusy("row");
    try {
      setData(await run());
      setRemoving(null);
      show(done);
    } catch (e) {
      show(e instanceof Error ? e.message : "That didn’t work.");
    } finally {
      setBusy("");
    }
  }

  const usingDefault = !data?.keys.some((k) => k.active);

  return (
    <main className="page">
      <Link to="/settings" className="btn quiet" style={{ marginBottom: 22 }}>Settings</Link>
      <h1>AI model</h1>
      <p className="lead">Use your own API key and choose the model I run on. Your provider bills you directly.</p>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {data && (
        <div className="row mt">
          <section className="card" style={{ flex: "1 1 380px" }}>
            <h2 style={{ marginBottom: 8 }}>Your models</h2>
            <div className="list-row" style={{ flexWrap: "wrap" }}>
              <div style={{ flex: "1 1 180px", minWidth: 0 }}>
                <strong style={{ fontWeight: 600 }}>Jarvis’s own</strong>
                <span className="muted small" style={{ display: "block", overflowWrap: "anywhere" }}>{data.default.model}</span>
              </div>
              {usingDefault ? (
                <Chip tone="done">In use</Chip>
              ) : (
                <button className="btn quiet" disabled={!!busy} onClick={() => void change(() => switchModel(null), "Back to Jarvis’s own model.")}>Use this</button>
              )}
            </div>
            {data.keys.map((k) => {
              const name = PROVIDERS[k.provider].name;
              return (
                <div key={k.provider} className="list-row" style={{ flexWrap: "wrap" }}>
                  <div style={{ flex: "1 1 180px", minWidth: 0 }}>
                    <strong style={{ fontWeight: 600 }}>{name}</strong>
                    <span className="muted small" style={{ display: "block", overflowWrap: "anywhere" }}>{k.model}</span>
                    <span className="muted small" style={{ display: "block" }}>Key ending in {k.hint}</span>
                  </div>
                  {k.active ? (
                    <Chip tone="done">In use</Chip>
                  ) : (
                    <button className="btn quiet" disabled={!!busy} aria-label={`Use ${name}`} onClick={() => void change(() => switchModel(k.provider), `Now using ${k.model}.`)}>Use this</button>
                  )}
                  <div style={{ flexBasis: "100%", display: "flex", gap: 10, flexWrap: "wrap" }}>
                    {removing === k.provider ? (
                      <>
                        <button className="btn danger" disabled={!!busy} onClick={() => void change(() => deleteModelKey(k.provider), `${name} key removed.`)}>Remove key</button>
                        <button className="btn quiet" onClick={() => setRemoving(null)}>Keep it</button>
                      </>
                    ) : (
                      <>
                        <button
                          className="link"
                          aria-label={`Change ${name}`}
                          onClick={() => {
                            pick(k.provider, k.model);
                            form.current?.scrollIntoView({ behavior: "smooth", block: "center" });
                          }}
                        >
                          Change
                        </button>
                        <button className="link" aria-label={`Remove ${name}`} onClick={() => setRemoving(k.provider)}>Remove</button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </section>

          {data.configured ? (
            <form ref={form} className="card" style={{ flex: "1.3 1 440px", display: "grid", gap: 18 }} onSubmit={save}>
              <h2>{saved ? `Change ${PROVIDERS[provider].name}` : "Add your key"}</h2>
              <div>
                <label className="lbl" htmlFor="provider">Provider</label>
                <select
                  id="provider"
                  className="field"
                  value={provider}
                  disabled={!!busy}
                  onChange={(e) => {
                    const next = e.target.value as ModelProvider;
                    pick(next, data.keys.find((k) => k.provider === next)?.model);
                  }}
                >
                  {Object.entries(PROVIDERS).map(([id, p]) => <option key={id} value={id}>{p.name}</option>)}
                </select>
              </div>
              <div>
                <label className="lbl" htmlFor="apikey">API key</label>
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <input
                    id="apikey"
                    className="field"
                    style={{ flex: "1 1 220px", width: "auto" }}
                    type="password"
                    autoComplete="new-password"
                    spellCheck={false}
                    placeholder={saved ? `Leave empty to keep the one ending in ${saved.hint}` : "Paste your key"}
                    value={key}
                    disabled={!!busy}
                    onChange={(e) => {
                      setKey(e.target.value);
                      setModels([]);
                    }}
                  />
                  <button type="button" className="btn quiet" style={{ minHeight: 50 }} disabled={!!busy || !hasKey} onClick={() => void check()}>
                    {busy === "check" ? "Checking…" : "Find models"}
                  </button>
                </div>
                <p className="small muted" style={{ marginTop: 6 }}>
                  <a href={PROVIDERS[provider].keys} target="_blank" rel="noopener noreferrer">Get a key from {PROVIDERS[provider].name}</a>
                </p>
              </div>
              <div>
                <label className="lbl" htmlFor="model">Model</label>
                <input
                  id="model"
                  className="field"
                  list="model-list"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={models.length ? "Choose or type a model" : "Type a model name, or press Find models"}
                  value={model}
                  disabled={!!busy}
                  onChange={(e) => setModel(e.target.value)}
                />
                <datalist id="model-list">{models.map((m) => <option key={m} value={m} />)}</datalist>
                {models.length > 0 && <p className="small muted" role="status" style={{ marginTop: 6 }}>{models.length} models found for this key.</p>}
              </div>
              {formError && <p role="alert" className="error">{formError}</p>}
              <button className="btn go" type="submit" disabled={!!busy || !hasKey || !model.trim()} style={{ justifySelf: "start" }}>
                {busy === "save" ? "Testing your key…" : "Test and save"}
              </button>
              <p className="small muted">
                I send one tiny request to test it. Your key is stored encrypted and never shown again. What you ask me, including any email or
                calendar details I read, goes to this provider.
              </p>
            </form>
          ) : (
            <section className="card" style={{ flex: "1.3 1 440px" }}>
              <h2>Own keys are off</h2>
              <p className="muted" style={{ marginTop: 6 }}>This server needs a TOKEN_ENCRYPTION_KEY before it can store API keys safely. See .env.example.</p>
            </section>
          )}
        </div>
      )}
      <Toast text={toast} />
    </main>
  );
}
