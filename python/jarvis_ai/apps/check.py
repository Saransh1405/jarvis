"""Compare an app's description in catalog.py with what its server really has. Run it after adding an app or when one stops working:

python -m jarvis_ai.apps.check notion

It uses the first account connected to that app on this server, only lists tools, and prints nothing about the account.
"""

import asyncio
import sys
from typing import Any

from jarvis_ai.apps import build_apps
from jarvis_ai.apps.catalog import BY_ID, App
from jarvis_ai.config.settings import Settings
from jarvis_ai.db import create_pool


def differences(app: App, real: list[dict[str, Any]]) -> list[str]:
    """What would fail, in plain words. An empty list means every name matches."""
    found = {t.get("name"): t.get("inputSchema") or {} for t in real}
    wrong = [f"{app.account_tool}: the server has no such tool"] if app.account_tool not in found else []
    wrong += [f"{name}: the server has no such tool" for name in sorted({n.remote for t in app.tools for n in t.about} - {*found, *(t.remote for t in app.tools)})]
    for tool in app.tools:
        if tool.remote not in found:
            wrong.append(f"{tool.name}: the server has no tool {tool.remote}")
            continue
        schema = found[tool.remote]
        fixed = {path.split(".")[0] for path in tool.fixed}
        sent = {tool.rename.get(name, name).split(".")[0] for name in tool.properties} | fixed
        always = {tool.rename.get(name, name).split(".")[0] for name in tool.required} | fixed
        if unknown := sent - set(schema.get("properties") or sent):
            wrong.append(f"{tool.name}: {tool.remote} doesn't take {', '.join(sorted(unknown))}")
        if missing := set(schema.get("required") or ()) - always:
            wrong.append(f"{tool.name}: {tool.remote} also needs {', '.join(sorted(missing))}")
    return wrong


async def main(app_id: str) -> int:
    settings = Settings()
    app = BY_ID.get(app_id)
    if app is None:
        print(f"No app called {app_id}. There is: {', '.join(BY_ID)}")
        return 2
    pool = await create_pool(settings.database_url)
    apps = build_apps(settings, pool)
    try:
        user = await pool.fetchval("SELECT user_id FROM app_connections WHERE app = $1 AND status = 'active' LIMIT 1", app_id) if apps else None
        if user is None:
            print(f"Connect {app.name} in Apps first.")
            return 2
        wrong = differences(app, await apps.tools(user, app))
    finally:
        if apps is not None:
            await apps.aclose()
        await pool.close()
    print("\n".join(wrong) or f"{app.name} matches.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
