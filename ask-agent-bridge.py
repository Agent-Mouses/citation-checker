#!/usr/bin/env python3
"""
Bridge script for broker_runner.py --ask-agent-script.
Usage: python3 ask-agent-bridge.py <agent_name> <prompt>

Uses the same Discord API approach as collab-mcp.py.
Reads DISCORD_BOT_TOKEN and COLLAB_AGENTS_JSON from environment.
"""
import json, os, sys, time, urllib.request, urllib.error

DISCORD_API = "https://discord.com/api/v10"
TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "")
TIMEOUT = 600
DONE_EMOJIS = {"🆗", "✅", "😱", "❌"}

# Load COLLAB_AGENTS_JSON: try env first, then read from agent config
_collab_json = os.environ.get("COLLAB_AGENTS_JSON", "")
if not _collab_json:
    try:
        _cfg = json.load(open("/host/home/.kiro/agents/policy-researcher.json"))
        _mcp = _cfg.get("mcp", _cfg.get("mcpServers", {}))
        _collab_json = _mcp.get("collab", {}).get("env", {}).get("COLLAB_AGENTS_JSON", "{}")
    except Exception:
        _collab_json = "{}"
AGENTS = json.loads(_collab_json)


def api(method, path, body=None):
    url = f"{DISCORD_API}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bot {TOKEN}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "CitationBridge/1.0")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def main():
    if len(sys.argv) < 3:
        print('{"judgement":"UNCERTAIN","confidence":0,"rationale":"missing args"}')
        sys.exit(1)

    agent_name, prompt = sys.argv[1], sys.argv[2]

    if agent_name not in AGENTS:
        print(f'{{"judgement":"UNCERTAIN","confidence":0,"rationale":"unknown agent: {agent_name}"}}')
        sys.exit(1)

    agent = AGENTS[agent_name]
    channel_id, bot_id = agent["channel_id"], agent["bot_id"]

    # Send message
    sent = api("POST", f"/channels/{channel_id}/messages", {"content": f"<@{bot_id}> {prompt}"})
    sent_id = sent["id"]

    # Poll for completion
    deadline = time.time() + TIMEOUT
    thread_id = None
    while time.time() < deadline:
        time.sleep(5)
        # Find thread
        if not thread_id:
            msg = api("GET", f"/channels/{channel_id}/messages/{sent_id}")
            t = msg.get("thread")
            if t:
                thread_id = t["id"]
        # Check done reaction
        msg = api("GET", f"/channels/{channel_id}/messages/{sent_id}")
        for r in msg.get("reactions", []):
            if r.get("emoji", {}).get("name", "") in DONE_EMOJIS:
                time.sleep(2)
                # Collect replies
                if thread_id:
                    messages = api("GET", f"/channels/{thread_id}/messages?limit=100")
                else:
                    messages = api("GET", f"/channels/{channel_id}/messages?after={sent_id}&limit=50")
                for m in reversed(messages):
                    if str(m.get("author", {}).get("id")) == str(bot_id):
                        content = m.get("content", "").strip()
                        if content:
                            print(content)
                            return
                print('{"judgement":"UNCERTAIN","confidence":0,"rationale":"no reply content"}')
                return

    print('{"judgement":"UNCERTAIN","confidence":0,"rationale":"timeout"}')


if __name__ == "__main__":
    main()
