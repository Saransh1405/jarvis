import { openFile, type FileRef } from "../lib/api";

/** The files a message came with, or that Jarvis made. Each opens in a new tab. */
export default function FileChips({ files, mine = true, onError }: { files: FileRef[]; mine?: boolean; onError: (e: unknown) => void }) {
  return (
    <ul className="sent-files" style={mine ? undefined : { justifyContent: "flex-start", alignSelf: "flex-start" }} aria-label={mine ? "Files you sent" : "Files made for you"}>
      {files.map((f) => (
        <li key={f.id}>
          <button type="button" className="btn quiet" onClick={() => void openFile(f.id).catch(onError)}>{f.name}</button>
        </li>
      ))}
    </ul>
  );
}
