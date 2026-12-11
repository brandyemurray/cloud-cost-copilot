"""MCP server exposing the five savings-agent tools to any MCP client (e.g. Claude Desktop).

Run:  python -m agent.mcp_server
"""
from mcp.server.mcpserver import MCPServer

from . import tools

server = MCPServer(
    name="cloud-cost-copilot",
    instructions=("You help a FinOps team find cloud savings. Use only numbers returned by the tools. "
                  "Cite finding ids for every claim. You can file proposals; a person approves them."),
)
for fn in tools.TOOLS:
    server.add_tool(fn)

if __name__ == "__main__":
    server.run()
