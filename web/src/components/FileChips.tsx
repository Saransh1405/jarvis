import { openFile, type FileRef } from "../lib/api";

/** The files a message came with. Each opens in a new tab. */
export default function FileChips({ files, onError }: { files: FileRef[]; onError: (e: unknown) => void }) {
  return (
    <ul className="sent-files" aria-label="Files you sent">
      {files.map((f) => (
        <li key={f.id}>
          <button type="button" className="btn quiet" onClick={() => void openFile(f.id).catch(onError)}>{f.name}</button>
        </li>
      ))}
    </ul>
  );
}
