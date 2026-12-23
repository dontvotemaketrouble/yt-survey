// Step 2: solve the n code with YouTube.js (independent of yt-dlp). It loads YouTube's current player
// JavaScript and runs the n transform, as a browser does. Records n before/after for each link.
import fs from "fs";
import { Innertube, Platform } from "youtubei.js";
const [inp, outp] = process.argv.slice(2);
const rows = JSON.parse(fs.readFileSync(inp, "utf8"));
const log = { library_version: null, steps: [] };
try { log.library_version = JSON.parse(fs.readFileSync("node_modules/youtubei.js/package.json", "utf8")).version; } catch {}
// YouTube.js needs a JavaScript evaluator for the player code (their documented setup).
Platform.shim.eval = async (data, env) => {
  const props = [];
  if (env.n) props.push(`n: exportedVars.nFunction("${env.n}")`);
  if (env.sig) props.push(`sig: exportedVars.sigFunction("${env.sig}")`);
  return new Function(`${data.output}\nreturn { ${props.join(", ")} }`)();
};
let yt;
try { yt = await Innertube.create({ retrieve_player: true, generate_session_locally: true }); log.steps.push({ step: "create", ok: true, player_id: yt.session.player?.player_id }); }
catch (e) { log.steps.push({ step: "create", ok: false, err: String(e).slice(0, 300) }); }
for (const r of rows) {
  r.n_solver = "youtubei.js";
  if (!yt || !r.url) { r.deciphered = null; continue; }
  try {
    const u = await yt.session.player.decipher(r.url, r.signatureCipher || undefined);
    r.deciphered = u;
    r.n_after = new URL(u).searchParams.get("n");
    r.n_changed = !!(r.n_after && r.n_after !== r.n_before);
  } catch (e) { r.decipher_err = String(e).slice(0, 300); }
  console.log(r.id, "n", r.n_before, "->", r.n_after, r.decipher_err || "");
}
fs.writeFileSync(outp, JSON.stringify({ log, rows }, null, 1));
