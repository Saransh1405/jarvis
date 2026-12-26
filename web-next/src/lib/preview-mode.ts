export type PreviewMode = "sample" | "empty" | "loading" | "error";
let mode: PreviewMode = "sample";
export const previewMode = () => mode;
export const setMode = (m: PreviewMode) => void (mode = m);
