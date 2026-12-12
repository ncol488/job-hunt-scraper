"""Send one sample alert to each Discord channel to check the webhooks work.

Run from the "discord-test" workflow (Actions tab -> discord-test -> Run workflow),
so it uses the same secrets as the real scraper. Doesn't touch seen.json.
"""
import json, os, sys, time
from common import WEBHOOKS, post, _message


def names(env_var):
    try:
        return sorted(json.loads(os.environ.get(env_var) or "{}"))
    except ValueError:
        return ["(couldn't read)"]


secret_names = [n for n in names("ALL_SECRETS") if n != "github_token"]
var_names = names("ALL_VARS")
print("Repository secrets this workflow can see:", secret_names or "none")
print("Repository variables this workflow can see:", var_names or "none")
for n in secret_names + var_names:
    u = n.upper()
    if u not in ("DISCORD_WEBHOOK", "DISCORD_WEBHOOK_SIMPLIFY") and ("SIMPL" in u or "DISCORD" in u):
        print(f"-> Found '{n}': close, but the name must be exactly DISCORD_WEBHOOK_SIMPLIFY.")
if "DISCORD_WEBHOOK_SIMPLIFY" in [v.upper() for v in var_names]:
    print("-> It's saved as a *variable*. Delete it there and add it on the Secrets tab instead.")

simplify_set = bool(os.environ.get("DISCORD_WEBHOOK_SIMPLIFY"))
separate = WEBHOOKS["simplify"] != WEBHOOKS["direct"]
print(f"DISCORD_WEBHOOK_SIMPLIFY secret found: {simplify_set}")
print(f"Simplify alerts go to a separate channel: {separate}")
if not simplify_set:
    print("-> The secret isn't reaching the workflow. Check its exact name and that it's a "
          "repository secret under Settings > Secrets and variables > Actions.")

ok = True
for channel in ("direct", "simplify"):
    sample = [{"channel": channel, "company": f"TEST ({channel} channel)",
               "title": "Sample Software Engineer Intern - ignore", "location": "Toronto, ON",
               "url": "https://example.com/test", "posted": int(time.time())}]
    result = post(channel, _message([sample]))
    print(f"{channel}: {'sent' if result else 'FAILED'}")
    ok = ok and bool(result)

sys.exit(0 if ok and separate else 1)
