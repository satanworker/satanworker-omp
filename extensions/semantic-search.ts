import { isAbsolute, relative, resolve } from "node:path";

const DEFAULT_LIMIT = 10;
const MAX_LIMIT = 50;
// colgrep ranks per file and lists the units that matched inside it; three are enough to pick a read range.
const MATCHES_PER_FILE = 3;
// The first search of a directory embeds all of it: about 6 minutes per 1,000 files on the 4-core VPS.
const INDEX_TIMEOUT_MS = 15 * 60 * 1000;

type Match = { line: number; end_line: number; name?: string; score?: number };
type Hit = {
	score?: number;
	unit?: { file?: string; line?: number; end_line?: number; name?: string; signature?: string };
	matches?: Match[];
};

// colgrep >= 1.8.4 JSON: one entry per file; `matches` holds the ranked units (code), empty for whole-file documents.
export function formatJsonResults(raw: string, cwd: string, limit: number): { text: string; hitCount: number } {
	const parsed: Hit[] = JSON.parse(raw);
	if (!Array.isArray(parsed) || parsed.length === 0) return { text: "No matches found.", hitCount: 0 };

	const hits = parsed.slice(0, limit);
	const lines: string[] = [];
	for (const hit of hits) {
		const unit = hit.unit ?? {};
		const absFile = unit.file ?? "(unknown file)";
		const file = absFile.startsWith(cwd) ? relative(cwd, absFile) : absFile;
		const matches = hit.matches ?? [];
		if (matches.length === 0) {
			const title = (unit.signature ?? unit.name ?? "").trim();
			lines.push(`${file}:${unit.line ?? 1}-${unit.end_line ?? unit.line ?? 1} ${title} [${(hit.score ?? 0).toFixed(2)}]`);
			continue;
		}
		for (const m of matches.slice(0, MATCHES_PER_FILE)) {
			const name = m.name ? `${m.name} ` : "";
			lines.push(`${file}:${m.line}-${m.end_line} ${name}[${(m.score ?? 0).toFixed(2)}]`);
		}
	}
	return { text: lines.join("\n"), hitCount: hits.length };
}

export default function semanticSearchExtension(pi: any) {
	const z = pi.zod;
	const semanticSearchSchema = z.object({
		query: z.string().describe("What the code or doc does, in plain language; include likely identifiers if you can guess them"),
		scope: z
			.enum(["all", "code", "docs"])
			.optional()
			.describe("code: source only; docs: Markdown only; all (default) lets docs and code compete"),
		path: z.string().optional().describe("Directory or file to search (default: current directory)"),
		glob: z.string().optional().describe("File glob filter (e.g. '*.ts'); overrides scope"),
		limit: z.number().optional().describe(`Maximum files returned (default ${DEFAULT_LIMIT}, max ${MAX_LIMIT})`),
	});

	let hasColgrep = false;

	async function ensureColgrepAvailable(cwd: string) {
		if (hasColgrep) return;
		const check = await pi.exec("colgrep", ["--version"], { cwd, timeout: 10_000 });
		if (check.code !== 0) {
			throw new Error("colgrep is not available in PATH. satanworker-omp packages it (tools/colgrep).");
		}
		hasColgrep = true;
	}

	pi.registerCommand("semantic-reindex", {
		description: "Rebuild semantic search index for the current project",
		handler: async (_args: string, ctx: { cwd: string; ui: { notify: (msg: string, kind: string) => void } }) => {
			await ensureColgrepAvailable(ctx.cwd);
			const init = await pi.exec("colgrep", ["init", "-y", "."], { cwd: ctx.cwd, timeout: INDEX_TIMEOUT_MS });
			if (init.code !== 0) throw new Error(init.stderr || init.stdout || "colgrep init failed");
			ctx.ui.notify("Semantic index refreshed", "success");
		},
	});

	pi.registerTool({
		name: "semantic_search",
		label: "semantic_search",
		description:
			"Find code or docs by meaning when you do not know the name: describe the behaviour ('where are sync conflicts resolved'). Returns file:line ranges with unit names. Known identifier or string: use grep. scope: code|docs.",
		promptSnippet: "Find code or docs by meaning when the identifier is unknown; grep for known names.",
		parameters: semanticSearchSchema,

		async execute(_toolCallId: string, params: {
			query: string;
			scope?: "all" | "code" | "docs";
			path?: string;
			glob?: string;
			limit?: number;
		}, signal: AbortSignal, _onUpdate: unknown, ctx: { cwd: string }) {
			await ensureColgrepAvailable(ctx.cwd);

			const searchPath = params.path
				? isAbsolute(params.path)
					? params.path
					: resolve(ctx.cwd, params.path)
				: ctx.cwd;
			const limit = Math.min(Math.max(Math.trunc(params.limit ?? DEFAULT_LIMIT), 1), MAX_LIMIT);

			// -y: index on demand (first search in a directory embeds it; later ones re-embed changed files only).
			// colgrep drops good files when -k is small, so ask for at least DEFAULT_LIMIT and cut afterwards.
			const args: string[] = ["--json", "-y", "-k", String(Math.max(limit, DEFAULT_LIMIT))];
			// colgrep honours only the last --include, so glob and scope cannot combine.
			if (params.glob) args.push("--include", params.glob);
			else if (params.scope === "code") args.push("--code-only");
			else if (params.scope === "docs") args.push("--include", "*.md");
			args.push(params.query, searchPath);

			const result = await pi.exec("colgrep", args, {
				signal,
				cwd: ctx.cwd,
				timeout: INDEX_TIMEOUT_MS,
			});

			if (result.code !== 0) {
				const text = (result.stderr || result.stdout || "").trim();
				if (text.toLowerCase().includes("no matches")) {
					return { content: [{ type: "text", text: "No matches found." }], details: { hitCount: 0 } };
				}
				throw new Error(text || "semantic_search failed");
			}

			const { text, hitCount } = formatJsonResults(result.stdout, ctx.cwd, limit);
			return {
				content: [{ type: "text", text }],
				details: { hitCount, query: params.query, path: searchPath, scope: params.scope, glob: params.glob, limit },
			};
		},
	});
}
