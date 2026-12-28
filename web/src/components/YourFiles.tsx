import { useState } from "react";
import { deleteFile, fetchFiles, fileSize, openFile, type StoredFile } from "../lib/api";
import { when } from "../lib/format";
import { useLoad } from "../lib/hooks";
import { ErrorNote } from "./ui";

const madeBy = (f: StoredFile) => (f.made ? `Made by Jarvis${f.version > 1 ? `, version ${f.version}` : ""}, ` : f.from_email ? "From an email, " : "");

/** What you attached in chats, what Jarvis made or opened in an email, and the room it takes. Hidden when this server doesn't keep files. */
export default function YourFiles() {
  const { data, error, reload } = useLoad(fetchFiles);
  const [asking, setAsking] = useState("");
  const [problem, setProblem] = useState("");
  const fail = (e: unknown) => setProblem(e instanceof Error ? e.message : "Something went wrong.");
  const remove = (f: StoredFile) => deleteFile(f.id).then(reload).catch(fail).finally(() => setAsking(""));

  if (error) return <ErrorNote text={error} retry={reload} />;
  if (!data?.on) return null;
  return (
    <section className="card mt">
      <div className="between" style={{ alignItems: "center", marginBottom: 10 }}>
        <h2>Your files</h2>
        <span className="muted">{fileSize(data.used)} {data.space ? `of ${fileSize(data.space)}` : "used"}</span>
      </div>
      {problem && <p role="alert" className="error">{problem}</p>}
      {data.files.length === 0 && <p className="muted">Files you attach, and the ones Jarvis makes or opens in your email, are kept here.</p>}
      {data.files.map((f) => (
        <div key={f.id} className="list-row" style={{ flexWrap: "wrap" }}>
          <div style={{ flex: "1 1 220px", minWidth: 0 }}>
            <button className="link" style={{ border: 0, padding: 0, background: "none", textAlign: "left", overflowWrap: "anywhere", minHeight: 44 }} onClick={() => void openFile(f.id).catch(fail)}>{f.name}</button>
            <p className="muted small">{madeBy(f)}{fileSize(f.size)}, {when(f.created_at)}</p>
          </div>
          {asking === f.id ? (
            <>
              <button className="btn danger" onClick={() => void remove(f)}>Yes, delete</button>
              <button className="btn quiet" onClick={() => setAsking("")}>Keep it</button>
            </>
          ) : <button className="btn quiet" aria-label={`Delete ${f.name}`} onClick={() => setAsking(f.id)}>Delete</button>}
        </div>
      ))}
    </section>
  );
}
