import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { Crash } from "@/components/app/crash";
import App from "./app";
import "./styles.css";

createRoot(document.getElementById("root")!).render(<StrictMode><BrowserRouter><Crash><App /></Crash></BrowserRouter></StrictMode>);
