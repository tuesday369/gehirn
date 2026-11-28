# Security

gehirn is a **local tool for one person on one machine**. It reads files and shows them in a browser tab. It is not built for several
users, for a network, or for the internet: do not put it behind a public proxy.

- [Reporting a problem](#reporting-a-problem)
- [Threat model](#threat-model)
- [What is in place](#what-is-in-place)
- [Redaction is a hint, not a proof](#redaction-is-a-hint-not-a-proof)
- [Known limits](#known-limits)
- [How to check these claims](#how-to-check-these-claims)

## Reporting a problem

If you find a way past one of the protections below, please report it **privately** (the private security advisory of the hosting
site, if it offers one) and without publishing the details first. A report with a minimal reproduction and the output of
`python3 -m gehirn doctor` is the most useful. This is a preview release maintained by one person; expect a reply in days, not hours.

## Threat model

**What is worth protecting.** The contents of the folder you point gehirn at (plans, task files, logs, and the steps and diffs that agents write into
their task folders may contain a key or a contact detail by accident), and the token of the running instance.

**Who it defends against**

| Attacker | Defence |
|---|---|
| A web page in your browser that tries to talk to the local server | origin and fetch-site checks on the login, `SameSite=Strict` cookie, strict content security policy, token needed for everything |
| Another user or process on the machine that does not know the token | the session lock on every request; the token is printed once and kept in memory only (but see [limit 2](#known-limits) about the cookie) |
| Hostile text inside the files that are shown (markup, scripts, control and bidirectional characters, very long lines) | one door for foreign text (redact, then escape), a CSP that allows no script on any page except the graph page, a nonce on the two scripts of that page |
| A hostile folder (links in place of files or folders, huge files, special files) | a read-only allow-list of places; every path below the served folder is opened one component at a time with `O_NOFOLLOW`, so a link anywhere below it is refused (`gehirn/fsafe.py`; [limit 7](#known-limits)); a named pipe cannot stall a page; size limits; a `topics.txt` pattern outside a small safe subset is ignored (see [limit 9](#known-limits)); a `.git` pointer out of the folder is not followed |
| Hostile or careless text in the files of the coding window (`events.jsonl`, `CHANGES.diff`): markup, control characters, huge lines, a key inside a diff, a line cut in the middle, a link in place of a file | the format is checked by one function that reader and writer share (`events.validate_event`); a line over 4 KiB is refused, a text over 300 characters is cut, only the last 256 KiB of the stream are read and the first, possibly cut line is dropped; a diff over 64 KiB is held back as a whole; redaction before cutting; no link is followed (`fsafe`); the browser writes steps and diffs as plain text and never as markup (the checker searches the new scripts for `innerHTML` and `insertAdjacentHTML`); a task is found by its point id from the snapshot, never by a path from the request |
| A swapped or tampered three.js, or a swapped module that it imports | each served script is pinned by its sha256 in `gehirn/boards.py`; a file that does not match is not served; the tag of the first module carries an SRI hash |
| A request that is built to confuse the server (bare CR in a header, a Content-Length that is not a number, a chunked body, any method but GET and POST) | a strict request parser that refuses before it reads a byte of the body |
| The network | the server binds `127.0.0.1` and refuses every other address, wildcard and host names included |

**Who it does not defend against**

- Anybody who can run code **as your user** on the machine. They can read the folder directly, read the token from your terminal
  or process list, and connect to loopback.
- Anybody who can see your terminal or its scrollback while the token is on it.
- A browser extension that reads pages.
- A secret that the redaction does not recognise (next section). Redaction protects against accidents, not against intent.
- An agent that writes **untrue** events. The stream is what the agent says about itself; the checker proves its format, not its truth. The lamp comes from the heartbeat and
  the gate ring from gate files, and the window marks a step as reported, never as proven.
- Anybody who can run `gehirn event` as your user and name a task folder under the served folder: the command checks the folder, not the caller ([limit 11](#known-limits)).

## What is in place

| Property | Mechanism | Evidence |
|---|---|---|
| Binds to loopback only | `server.check_address` refuses everything but a loopback IP, at the server class itself, so a later edit of an argument cannot open it | `python3 -m gehirn doctor`; tests `tests/test_server_*.py`; mutants "binding 0.0.0.0" (two variants) |
| Login with a token that is new at every start | `secrets.token_urlsafe`, printed once, compared with `hmac.compare_digest`; the session cookie is signed with a key derived from the token, so a restart ends all sessions | mutants "token compared with ==", "session signature not checked", "session never expires" |
| Cookie | `HttpOnly`, `SameSite=Strict`, `Path=/`; `Secure` only behind an HTTPS front (not available from the command line). The language cookie `gehirn_lang` is a second cookie: it holds one of the two words `en` and `de`, is set only by the language switch, and is not `HttpOnly` because the page script writes it; any other value is ignored | mutants "session cookie without HttpOnly", "session cookie SameSite dropped" |
| Login rate limit | 5 failed logins per 5 minutes, counted **after** the origin check | mutant "no login rate limit" |
| Origin and fetch-site checks | a login from another origin, or a cross-site fetch, is refused | mutants "origin not checked", "fetch-site not checked" |
| Read-only | the only `POST` is the login form; the graph routes refuse writes; the collectors write nothing and start no process | mutants "graph routes accept writes", `collector-writes`, `collector-starts-process`; a test that searches the source for process calls |
| Strict request parser | refuses a broken header block, a bare CR, a bad `Content-Length`, a chunked body, a body over 64 KiB, every method but GET and POST | mutants "bare CR accepted", "body size not limited", "any method accepted without the gate" |
| Content security policy | `default-src 'none'` on every page; the graph page alone gets `script-src` with one nonce per answer and the one source `'wasm-unsafe-eval'` for the Rust core (no `'self'`, no `'unsafe-inline'`, no `'unsafe-eval'`: `eval` and `new Function` stay blocked, measured) and `connect-src 'self'`; every script tag carries an SRI hash; a module that another module imports is guarded by the server's pin, not by SRI. Loading three.js as a module needed **no change** of this policy: measured with a control that must be blocked ([docs/CSP-3D.md](docs/CSP-3D.md)) | mutants "strict CSP dropped", "fixed nonce"; `tools/csp_probe.py` |
| Headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store`, no server name | mutant "server name shown" |
| Vendored libraries are pinned | the graph library and three.js (with `OrbitControls`) are served only when their sha256 equals the one pinned in `gehirn/boards.py`; the graph library makes no network calls, and its HTML tooltip is switched off in favour of one that writes plain text; what was searched in each library, and how three.js was compared with its published package, is recorded in [gehirn/static/README.md](gehirn/static/README.md). Nothing is loaded from the network | mutant `library-pin-off`; a test that serves a file with a wrong pin |
| The new read paths are read-only and found by id | `/gehirn/pulse.json`, `/gehirn/work/<id>.json` and `/gehirn/card/<id>.json` need the login, accept `GET` only, answer 404 for an id that is not in the snapshot, and never take a path; the answer of the first is at most 64 KiB and is built once per 5 seconds. The card route matches its address whole, reads the plan from the snapshot and not from the file, and answers an invented id, a point that is not a plan and a withheld plan with the same status, the same headers and the same body | the tests of the three routes and their mutants; `tests/test_card.py`, `tests/mutation_probe_card.py` |
| The event stream is validated when it is read and when it is written | one function decides what a line is (kind, required fields, limits); an unknown kind, a missing field or a line that is not JSON is counted as "not recognised" and not shown; a time more than 5 minutes ahead is "future" | the tests of `gehirn/events.py` and the mutants of the strands that read the stream |
| The writer is separate and narrow | `python3 -m gehirn event` appends one valid line of at most 4 KiB with one `write`; the task folder must lie under `<root>/tasks/` and must not be a link; the file is opened with `O_APPEND` and `O_NOFOLLOW`; it never writes a tool input, a command or file content; it rotates `events.jsonl` to `events.1.jsonl` at 1 MiB and never cuts a file | the tests of `gehirn/event.py` (a folder outside `tasks/`, a link and `..` write 0 lines; two writers at once tear no line) |
| Steps and diffs are redacted when they are read | every text goes through `redact`, then is cut; a diff is redacted as a whole before it is cut | the mutant "cut before redacting" applied to the new paths |
| The browser writes text, not markup | the coding window, the neuron list and the plan card use `textContent`; no `innerHTML`, no `insertAdjacentHTML` in the new scripts | a checker that searches the new scripts, and a mutant that puts `innerHTML` into the window; for the plan card the node tests `tests/js/plan-panel.test.mjs` (they record every forbidden write) and a mutant in `tests/mutation_probe_card.py` |
| Reads stay below the served folder | one module opens every path below the root one component at a time with `O_NOFOLLOW` and no check-then-open gap; a link in the middle or at the end of a path is refused (plan short names are read as text, never opened); a file that is not regular (a named pipe) is refused without waiting; `topics.txt` has a size limit | `tests/test_fsafe.py`, `tests/test_collect_confined.py`, `tests/test_topics_file.py`; graph-probe mutants `links-are-followed`, `folder-links-followed`, `plans-folder-leaves-root`, `git-pointer-leaves-root` |
| No path from a visitor | a file is shown only by a point id from the server's own snapshot (`/gehirn/file/<id>`) | `tests/test_boards_*.py` |
| Redact, then cut | every shortening works on redacted text; a line too long to redact whole is replaced as a whole | mutants "cut before redacting", `cut-before-redaction`, `excerpt-not-redacted` |
| One door for foreign text | `display_text` = redact, escape | mutants "display_text without redaction", "display_text without escaping" |
| Data for the browser cannot close a script tag | `<`, `>` and `&` are escaped in the JSON the page loads | mutant `data-json-angle-brackets` |

The mutants are in [tests/mutation_probe_server.py](tests/mutation_probe_server.py) and
[tests/mutation_probe_graph.py](tests/mutation_probe_graph.py); each one breaks the code in one way and requires a test to fail
([how that works](docs/METHOD.md#a-check-counts-only-after-it-was-seen-failing)).

## Redaction is a hint, not a proof

Before any text is shown or shortened, gehirn hides what looks like:

- keys: a known prefix (`sk-`, `ghp_`, `gho_`, `ghs_`, `hf_`, `xox…`) followed by 16 or more characters, `AKIA` plus 16, and any run of 32 or
  more letters, digits, `_` and `-` that has upper case, lower case and a digit;
- the **value** after a secret word (`password`, `passwd`, `passphrase`, `token`, `secret`, `api key`, `bearer`) and a `:` or `=`;
- mail addresses, phone numbers that start with `+` (any Unicode space separator or a tab between the groups, so also a no-break, narrow or ideographic space), coordinate pairs with at least four
  decimals each, home folders in paths;
- family and location words in English and German (`daughter`, `wife`, `family`, `location`, `birthday`, `Familie`, `Geburtstag`,
  `Standort`, …), and, in tables, the cell next to such a word or the whole column under it;
- control characters (all but line break, carriage return and tab), zero-width, format and tag characters, bidirectional marks, variation selectors and
  invisible fillers (they are removed before the patterns run, so `Pass<U+0001>word: x` is read as the word it looks like).

That is a **deny list**. Free text cannot be put on an allow list, so a deny list is the best this tool can do, and it has holes.
The cases below are measured, not guessed: [docs/evidence/redaction-cases.tsv](docs/evidence/redaction-cases.tsv) holds invented samples
for each row, and `python3 tools/redaction_cases.py` fails if the code and this table ever disagree (in either direction: closing a
gap turns it red until the row is moved).

| Not recognised | Example (invented) |
|---|---|
| a secret word without `:` or `=` | `my password is hunter2`, `Authorization: Bearer abc.def.ghi` |
| a secret word that is written differently | a look-alike letter from another alphabet, letters spaced apart, a word in a language other than English and German |
| hexadecimal strings without capitals | 40 hex digits (kept on purpose: a commit id looks the same) |
| contact data in another shape | `someone at example dot org`, `0171 3920004`, `(030) 23125123` |
| positions in another shape | two decimals, degrees and minutes, a label word between the numbers |
| network names | IP addresses (also those of a private VPN), host names |
| names of people | the name after a family word: `my [private] Anna` is the best case |
| street addresses | `address: 1 Example Street` outside a table |
| a key that is split by a space | the first part is hidden, the rest stays |
| a secret word in German other than `Passwort` | `Kennwort: hunter2` |
| a key written URL-encoded | `token%3Dhunter2` |
| positions with a decimal comma | a pair of numbers with a comma as the decimal sign, four decimals each |
| a family word inside a longer word, or in the plural | `Stieftochter`, `stepdaughter`, `sons` |
| a secret word in quotes, inside a longer name, or in a short form | `{"password": "…"}`, `cfg = {'secret': '…'}`, `DB_PASSWORD_PROD = "…"`, `db_pass: "…"` |
| a credential in a header, a short token, a key with a slash | `Authorization: Basic …`, `glpat-…` under 32 characters, `aws_secret_access_key = …/…` |
| the body of a private key block | the base64 lines between `BEGIN … PRIVATE KEY` and `END` |
| home folders of other systems | `/Users/<name>/…`, `C:\Users\<name>\…` |

Three more things follow from the design:

- **False hits.** The family and location words are matched as words, so ordinary text such as "the location of the file" or a
  variable called `family` is hidden too. The tool prefers a hole in a sentence to a leak.
- **Long lines.** A line over 4,000 characters cannot be redacted whole and is replaced by `(too long)`; a source file that was
  cut at its size limit shows a note instead of an excerpt.
- **Steps and diffs.** The same deny list is applied to every step text and every line of a diff before anything is cut. A diff shows lines of source code and
  configuration, which hold keys more often than prose does, and every hole in the table above is open there as well. A diff over 64 KiB is not shown in part.
  **So the coding window shows diffs largely unredacted.** It is meant for your own machine (the server answers on loopback only), not for a shared screen:
  quoted secret words, private key blocks, home folders of other systems, VPN addresses and names of people come through, as the rows above and the table of
  cases show. Rules for these shapes are planned for a later version. For screenshots, turn on the privacy view, which hides step texts and diff lines.

**No list of your own.** The word lists are fixed in the code. The tool this one grew out of could load extra patterns from a file, so that
you could add names of your own; this preview deliberately does not. If names matter, hide them at the source, or add a rule to
`_DENY_RULES` in [gehirn/redact.py](gehirn/redact.py) and a row to the table of cases.

**What to do with that.** Do not point gehirn at a folder whose files you would not want to see on your screen. Look at a screenshot
before you share it; the 3D view has a switch (*Privacy view*) that replaces names, titles and paths by neutral labels and hides step texts and diff lines in the coding window, which helps with a photo of the
screen and is not a guarantee. If your files contain things in the shapes above, hide them at the source.

## Known limits

1. **The login counter is shared by every local client.** All of them reach the server from `127.0.0.1`, so the limit of 5 failed
   logins per 5 minutes is one counter for the whole machine. A local script that posts wrong tokens *without* an `Origin` header can
   lock the login for five minutes. That is a denial of service for the login page, not a way in. A foreign web page cannot do it:
   its request is refused by the origin check **before** it is counted.
2. **The session cookie goes to every port on `127.0.0.1`.** Browsers do not bind a cookie to a port, so any other web server on this
   machine that you open in the same browser receives the cookie `gehirn-session` with your request. A script on the pages cannot read
   it (it is `HttpOnly`), cross-site requests are still refused, and a restart ends the session; but on a machine with other users,
   do not browse their local servers in the browser that holds a session.
3. **The token is in your terminal.** It is printed once at start. Scrollback, a terminal log or a pasted screenshot of the terminal
   contain it until the server is stopped; a restart makes a new one.
4. **The server does not look at the `Host` header.** A page that rebinds a name to `127.0.0.1` can at most fetch the login form: the
   session cookie is bound to the real address, the login needs the token and must pass the origin check. No test covers this case yet.
5. **Plain HTTP.** On loopback that is fine; for an HTTPS front, `App(secure_cookie=True)` sets the `Secure` flag, but the command line
   has no switch for it. The tool is not meant to be proxied.
6. **The preview has not been through an outside audit.** What it has been through is described in
   [How this repository is checked](README.md#how-this-repository-is-checked) and in the [method](docs/METHOD.md): reviews, mutation
   probes and a red-team pass are working practice, not a certificate.
7. **No link is followed, not even a harmless one.** Every path below the served folder is opened one component at a time without
   following links, so a plan folder, a task folder or a single file that is a link is treated as missing, also when it points to
   another place inside the same folder. The one exception is the short name of a plan (`plans/<short>.md` pointing at a
   `PLAN-*.md` next to it): its target text is read as a name and never opened through the link. If you keep other things as
   links, copy them in. The served folder itself may be a link (that is your choice). This is the price of one rule without
   exceptions. A folder that somebody else can change can still hold text that the redaction does not catch (see above) and files
   up to the size limits, so serve folders you would also show on your screen.
8. **Redaction gaps** (above). Some hardening of the code this one grew out of, for national phone numbers, positions with a word
   between the numbers, hemisphere letters and names after family words, has not been ported yet. They are listed in the table as gaps
   and will be closed in a later release.

9. **`topics.txt` patterns are limited, not proven harmless.** Python cannot interrupt a regular expression, so a pattern is taken only if it uses
   literals, classes, anchors and at most eight alternatives, and either has up to two groups (never quantified) and no quantifier, or has one
   quantifier and no group; it is at most 100 characters long and is tried on the first 80 characters of a task name; at most 50 topics are read. That
   removes the exponential case (`^(a+)+$` took 5 s on 27 characters) and the case the first version of this subset still let through (two groups and
   two quantifiers: 55 to 66 ms per task name and topic, 19.8 s for three task folders and 50 such lines). What remains is small per call and capped
   in the sum: the slowest accepted patterns that a search over the allowed grammar found take up to about 1 ms per call on 80 characters (the search
   gives a lower bound, not a proof), and one snapshot spends at most one second in all inside the pattern calls: the sum of their durations, not the
   time since the first answer, so the other work around them (cutting and redacting the status lines) does not count and a large harmless folder
   keeps its topics; after that the remaining task names go to the topic `other`. Measured on the development machine (Python 3.11 and 3.14, 25
   October 2026, not a guarantee): three task folders with 50 such lines build in 15 ms, 200 task names against 50 such topics take 0.1 to 0.4 s, and
   5,000 names against 50 topics stop at the budget after 1.0 s. A hostile folder can therefore delay a page by about a second, not by hours. A
   pattern outside the subset is ignored like a broken one, without a message.
10. **The event stream and the diff are the agent's own statement.** A step that says "tests pass" is a line that somebody wrote. The window shows the strength of the
    evidence of a gate (proven, reported, unknown) and never turns a reported step into a proven one. If it matters, read the gate file and the test output yourself.
11. **The writer checks the folder, not the caller.** Anybody who can run `python3 -m gehirn event` as your user can append valid lines to any task folder under the
    served folder, and anybody who can write a file there can write `events.jsonl` or `CHANGES.diff` directly. That is the same trust as for the heartbeat line; it is not a way
    past the browser, and what they write is checked and redacted when it is read.
12. **The hook for Claude Code is an example that you install yourself.** It runs on every tool call of your agent, so read it before you put it into your settings. It
    never writes a command or file content, and it exits with 0 when it fails itself, so a broken hook is silent. It has been checked with recorded inputs, not yet in a live session.
13. **News arrives late.** The 3D view asks every 5 seconds and the server reuses its answer for 5 seconds, so a neuron can fire up to about ten seconds after the event. The wall and the graph
    keep their older time limits.

## How to check these claims

```
python3 -m gehirn doctor                 # Python version, loopback refusal, script hashes
python3 -m unittest discover             # the whole suite (includes the server and redaction tests)
python3 tests/mutation_probe_server.py   # break the code in many ways, one at a time; every one must turn a test red
python3 tools/redaction_cases.py         # the table of known gaps against the code
python3 tools/facts.py check             # the numbers in the docs against the measurement of this code
python3 tools/brain_layout_ref.py --check  # the 3D layout formula against its golden file (ten test points)
python3 tools/csp_probe.py --three-dir DIR # three.js under the nonce policy, with controls (needs headless Chrome)
```
