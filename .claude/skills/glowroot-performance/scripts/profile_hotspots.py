"""Summarize a Glowroot thread profile (JSON on stdin).

Use when the MCP server-side summary is not readable. Accepts:
  - a full JSON-RPC response of get_trace_profile / get_transaction_profile
    called with "raw": true  -> result.structuredContent.rootNodes
  - the bare structuredContent         -> {"unfilteredSampleCount", "rootNodes"}
  - backend/transaction/profile        -> {"profile": {"unfilteredSampleCount", "rootNodes"}}

Usage:
  curl -s -X POST <base>/mcp -H 'Content-Type: application/json' \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_trace_profile","arguments":{"traceId":"<id>","raw":true}}}' \
    | python profile_hotspots.py [--include com.liferay,com.acme] [--top 25]
"""

import argparse
import collections
import json
import sys


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--include", default="", help="comma-separated frame prefixes to rank (default: all non-JDK/Tomcat frames)")
	parser.add_argument("--top", type=int, default=25)
	args = parser.parse_args()

	data = json.load(sys.stdin)

	if "result" in data:
		data = data["result"].get("structuredContent", data["result"])

	profile = data.get("profile", data)
	roots = profile.get("rootNodes", [])
	total = sum(node["sampleCount"] for node in roots)

	if not total:
		print("No samples (profile empty, or filtered by an empty include/exclude parameter).")
		return

	includes = [prefix for prefix in args.include.split(",") if prefix]
	trunk = (
		"java.", "jdk.", "sun.", "org.apache.catalina", "org.apache.tomcat", "org.apache.coyote", "jakarta.servlet", "javax.servlet",
		"org.eclipse.equinox.http", "org.apache.felix.http",
		"com.liferay.shielded.container", "com.liferay.portal.kernel.servlet.filters", "com.liferay.portal.servlet.filters",
		"com.liferay.portal.kernel.servlet.BaseFilter", "com.liferay.portal.kernel.servlet.Try",
		"com.liferay.portal.spring.aop", "com.liferay.portal.spring.transaction", "org.osgi.util.tracker",
	)

	inclusive = collections.Counter()
	self_samples = collections.Counter()
	leaf_states = collections.Counter()

	def walk(node, ancestors):
		frame = node["stackTraceElement"]
		count = node["sampleCount"]

		if frame not in ancestors:
			inclusive[frame] += count

		children = node.get("childNodes", [])
		child_total = sum(child["sampleCount"] for child in children)

		if count > child_total:
			self_samples[(frame, node.get("leafThreadState", ""))] += count - child_total
			leaf_states[node.get("leafThreadState", "?")] += count - child_total

		for child in children:
			walk(child, ancestors | {frame})

	for root in roots:
		walk(root, frozenset())

	def interesting(frame):
		if frame.startswith(trunk):
			return False

		return not includes or frame.startswith(tuple(includes))

	print(f"Samples: {total}")
	print("Leaf thread states: " + ", ".join(f"{state} {100 * count / total:.1f}%" for state, count in leaf_states.most_common()))

	print(f"\nTop inclusive frames ({'include=' + args.include if includes else 'excluding JDK/Tomcat trunk'}):")

	for frame, count in [item for item in inclusive.most_common() if interesting(item[0])][: args.top]:
		print(f"  {100 * count / total:5.1f}%  {count:5d}  {frame}")

	print("\nHot path (heaviest child at each level, stops below 5%; shows where the share drops, then the tail):")

	path = []
	nodes = roots

	while nodes:
		node = max(nodes, key=lambda candidate: candidate["sampleCount"])

		if 100 * node["sampleCount"] / total < 5:
			break

		path.append(node)
		nodes = node.get("childNodes", [])

	# For each share level, keep the deepest application frame before the share drops:
	# that is the frame whose children split the work.

	shown = set()
	candidate = None

	for index, node in enumerate(path):
		if interesting(node["stackTraceElement"]):
			candidate = index

		if candidate is not None and (index == len(path) - 1 or path[index + 1]["sampleCount"] != node["sampleCount"]):
			shown.add(candidate)
			candidate = None

	shown.update(range(max(0, len(path) - 8), len(path)))
	last = -1

	for index in sorted(shown):
		if index != last + 1:
			print("         ...")

		print(f"  {100 * path[index]['sampleCount'] / total:5.1f}%  {path[index]['stackTraceElement']}")
		last = index

	print("\nTop self (leaf) frames:")

	for (frame, state), count in self_samples.most_common(args.top):
		print(f"  {100 * count / total:5.1f}%  {count:5d}  {state:13s} {frame}")


if __name__ == "__main__":
	main()
