"""The MCP server (mcp/server.py) as a Gradio app, for hosts that run Gradio apps, such as a Hugging Face space.

    python app.py

The page at / says what the server is; the MCP endpoint is at $MCP_PATH (/mcp) beside it. Upload this file, its
requirements.txt and README.md to the root of the space, with mcp/server.py, scripts/ and skills/ of the repository."""

import asyncio
import importlib.util
import os
import sys
from pathlib import Path

if os.environ.get("SPACES_ZERO_GPU"):
    # Hugging Face's ZeroGPU hardware stops an app that marks no function as using the GPU. Nothing here uses one,
    # and CPU basic hardware suits this server better; this only lets it start where ZeroGPU is what the space has.
    import spaces  # before gradio, which it hooks into

    @spaces.GPU
    def unused():
        return None

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")  # the page reports nothing about its use

import gradio as gr  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402

os.environ.setdefault("HOST", "0.0.0.0")  # behind the host's proxy, so requests arrive under its name
HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "mcp" / "server.py").exists() else HERE.parents[1]  # the space's root, or this repository
spec = importlib.util.spec_from_file_location("mcp_server", ROOT / "mcp" / "server.py")
mcp_server = sys.modules["mcp_server"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp_server)

mcp_app = mcp_server.http_app()
app = FastAPI(lifespan=lambda _: mcp_server.server.session_manager.run())
app.router.routes.extend(r for r in mcp_app.routes if getattr(r, "path", "") in (mcp_server.PATH, "/files/{name}"))  # before the page, which takes every other path

with gr.Blocks(title="maniva environment data") as page:
    gr.Markdown(
        "# maniva environment data, as an MCP server\n\n"
        "Daily weather, surface elevation and soil properties for points such as farms and trial sites, served over the "
        "Model Context Protocol. The server reads the data stores, so an AI assistant whose own network blocks them can still answer.\n\n"
        "Add this space's MCP endpoint as a connector in your assistant. This page has nothing to click.\n\n"
        "Tools: " + ", ".join(f"`{t.name}`" for t in asyncio.run(mcp_server.server.list_tools())) + ".\n\n"
        "The code, the sources and what to cite: [AgrDataSci/environment-data](https://github.com/AgrDataSci/environment-data)."
    )
# no server-side rendering: where a host turns it on, its Node process takes the port this app must listen on
app = gr.mount_gradio_app(app, page, path="/", ssr_mode=False)

if __name__ == "__main__":
    uvicorn.run(app, host=os.environ["HOST"], port=int(os.environ.get("GRADIO_SERVER_PORT") or os.environ.get("PORT") or 7860))
