import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App, createQueryClient, preloadPages } from "./app/App";
import { preloadAccount, reloadAfterUpdate, startAtDashboard } from "./app/entry";
import { watchForUpdates } from "./app/update";
import "./styles.css";
import "./dashboard.css";
import "./polish.css";
import "./features.css";
import { detectLanguage, loadCatalog } from "./i18n";
import { registerServiceWorker } from "./pwa";
import { applyTheme, getTheme } from "./theme";

applyTheme(getTheme());
registerServiceWorker();
reloadAfterUpdate();
watchForUpdates();
startAtDashboard();

const queryClient = createQueryClient();
preloadAccount(queryClient);

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");

// The browser's language first, so the first screen is not shown in English and then replaced.
void loadCatalog(detectLanguage())
  .catch(() => loadCatalog("en"))
  .then(() => {
    createRoot(root).render(
      <StrictMode>
        <App queryClient={queryClient} />
      </StrictMode>,
    );
    preloadPages();
  })
  .catch(() => {
    // No texts at all: the network failed before any language was ever kept here.
    const retry = document.createElement("button");
    retry.textContent = "Try again · Riprova";
    retry.onclick = () => window.location.reload();
    root.replaceChildren(retry);
  });
