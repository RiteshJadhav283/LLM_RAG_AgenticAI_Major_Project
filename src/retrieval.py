"""MCP transport used by the application and its evaluation runner."""
import asyncio
import concurrent.futures
import json
import sys
from pathlib import Path

from langchain_core.tools import tool
from mcp import ClientSession, StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def request(module, name, arguments):
    server = StdioServerParameters(command=sys.executable, args=["-m", module], cwd=str(ROOT))
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool(name, arguments)
            if result.is_error:
                raise ValueError(f"{name}: {result.content[0].text}")
            return json.loads(result.content[0].text)


@tool
def load_snapshot(patient_id: str, encounter_id: str) -> dict:
    """Fetch notes and structured data for one encounter from local MCP servers."""
    from src.tools import lookup_labs, read_medications, analyze_vital_trends
    args = dict(patient_id=patient_id, encounter_id=encounter_id)

    async def read():
        return await asyncio.gather(
            request("mcp_servers.ehr_server", "read_encounter", args),
            request("mcp_servers.notes_server", "read_encounter_notes", args))

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        record, notes = asyncio.run(read())
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            record, notes = pool.submit(asyncio.run, read()).result()
    return {"demographics": {k:v for k,v in record.items() if k not in ("labs","medications","vitals","pending_orders")},
            "notes": notes["notes"], "labs": lookup_labs.invoke({"record":record}), "vitals": analyze_vital_trends.invoke({"record":record}),
            "medications": read_medications.invoke({"record":record}),
            "orders": [o for o in record["pending_orders"] if o["status"] == "pending"]}
