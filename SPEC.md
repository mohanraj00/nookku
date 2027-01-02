# Nookku specification, v1.1

The version of this spec is the version of the record format (section 2), not the version of the package. Spec version 1.1 includes the row versions `0.1` to `0.6`: a reader of this spec reads each of them. A new row version needs a new spec version ([docs/reference/compatibility.md](docs/reference/compatibility.md#the-spec-version-and-the-row-versions)).

This file defines the two records and the audit. The conformance cases in `conformance/` are the executable form of this file. If the code and this file disagree, the code is wrong.

## 1. Parts

- **Tester:** a person who types messages in a coding harness (Claude Code or Codex), or on the chat page (section 5).
- **Relay:** the harness extension, or the chat page (section 5). It sends each tester message to the agent and shows each reply to the tester. The model does not write either direction.
- **Agent:** the chat agent under test.
- **Tap:** a proxy between the relay and the agent. It forwards each request and each response without change. In stdio mode (section 4.2), the tap also starts the agent.
- **Entry:** in stdio mode, the command that the tap starts. It is a thin wrapper that starts the app under test and speaks the agent contract (section 6). It is test code, not app code.
- **Test:** one run of the entry, from `start` to `end` (section 7).

Two processes write two records. The relay writes the **relay record**: what the tester typed and what the tester saw. The tap writes the **tap record**: what the agent received and what it sent. The audit compares the two records.

## 2. Record format

Each record is a UTF-8 JSONL file. Each line is one JSON object. Each object has a version `v` and a `type`. A writer writes `"v": "0.2"`, except for the row of a failed stream (section 2.1), which has `"v": "0.3"`. A reader accepts `"0.1"`, `"0.2"`, `"0.3"`, `"0.5"` and `"0.6"`. The tap record also uses `"0.4"` for SSE parts and WebSocket frames. A row with attachments has `"v": "0.5"` (section 2.4). An exchange or a turn with structured input has `"v": "0.6"` (section 2.5). A type or a field that this section marks as 0.2 is not valid in a `"0.1"` row. A `"0.3"` row can have each type and field of a `"0.2"` row. Each text field has a `<field>_sha256` field: the SHA-256 of the UTF-8 bytes of the text, in lower-case hex. If the text is `null`, its hash is `null`. `ts` is a Unix time in seconds.

**Compatibility.** Each release reads each row version of each older release. A change that an older reader can read with a wrong result gives the changed rows a new version. [docs/reference/compatibility.md](docs/reference/compatibility.md) gives the row versions that each release writes and reads, and the rule for a change.

**Version 0.3.** The row of a failed stream has a 2xx status and `reply: null`. A reader of verbatim-relay 0.2.0 refuses this row as `record_invalid`, because it does not know the rule of a failed stream. Thus this row has version 0.3, and a 0.2.0 reader gives an error that names the version. The other exchange rows keep version 0.2. A row of a failed stream with version `"0.1"` or `"0.2"` is not valid.

Each string in a row, as a field name or as a value, holds only Unicode scalar values. JSON can escape a lone UTF-16 surrogate, for example `"\ud83d"`, but UTF-8 cannot encode it. A row with a lone surrogate is not valid.

A row with `NaN`, `Infinity` or `-Infinity` is not valid. These are not JSON values, but Python `json.loads` accepts them. The reader refuses them, as `JSON.parse` does. The cases are `nan_in_the_relay_record` and `infinity_in_the_tap_record` in [`conformance/cases/`](conformance/cases/).

A line with JSON that nests too deep for the parser is not valid. Up to Python 3.13, `json.loads` raises `RecursionError` for such a line, not a JSON error. Python 3.14 reads JSON of more than 100,000 levels. Thus the reader also refuses JSON that nests deeper than 10,000 levels. The reader refuses the line with the error `not JSON (the JSON nests too deep)`. The depth that is too deep depends on the parser, and it is 10,000 levels at most. The case `json_nests_too_deep` in [`conformance/cases/`](conformance/cases/) has a line with 100,000 levels. Each other reader of a file of the test folder (section 7.2) or of a harness session file (section 7.3) treats such a file or line as a file or line that is not JSON. It gives its error or its finding, not a traceback.

Each record has one reader with one rule: `record.read_rows` in Python. The reader checks each line with the rules of section 3.1 (`record_invalid`). If a line is not valid, or a hash does not match its text, the reader stops with an error that names the file and the line. It never skips a line. The audit, the relays, the end of a test, the trace (section 8) and the transcript with the trace (section 9.2) use this reader. If a record file does not exist, the audit stops with `record_missing`. The relays, the end of a test, the trace and the transcript with the trace read a file that does not exist as a record with no rows.

The relays refuse a message with a lone surrogate (section 5). The other writers do not write a relayed message or reply: the OTLP receiver (section 7.5), the backend proxies (section 7.6), the model API proxies (section 7.7) and the trace (section 8). The `detail` of a `blocked_call` row (section 2.2) and the error text of a turn with `ok: false` (section 5) are not a relayed message or reply either. If a string that one of these writers writes has a lone surrogate, the writer writes its escape text in its place. The escape text is a backslash, `u` and 4 lowercase hex digits. For example, U+D83D becomes the 6 characters `\ud83d`, which JSON writes as `"\\ud83d"`. Thus a write never fails on a lone surrogate.

### 2.1 Tap record

`exchange`: one request that the adapter parsed, and its response.

| Field | Type | Meaning |
|---|---|---|
| `input` | string | The message that the agent received, as the adapter extracts it. |
| `status` | integer or null | The HTTP status of the agent's response, or 200 for a complete WebSocket reply. `null` if the agent did not respond, or if its reply or its error has a lone surrogate (section 4). |
| `reply` | string or null | The reply that the agent sent, as the adapter extracts it. It is `null` if, and only if, the status is not 2xx or is `null`, or the stream failed. |
| `error` | string | Optional. Why `reply` is `null`. |
| `started` | number | Optional, 0.2. The Unix time when the tap sent the request to the agent. `ts` is the time when the tap wrote the row. |
| `replied` | number | Optional, 0.2. Only for a second message in stdio mode (section 4.2), if its reply line came during the turn of the message before it: the Unix time when the tap got the reply line. The tap writes the row later, after the row of that message. |
| `stream` | object | Optional, 0.2. The tap writes it if the response is a stream (section 4.1). `sha256` is the SHA-256 of the raw response body, as the tap forwarded it, in lower-case hex. `bytes` is the size of that body. |
| `attachments` | list | Optional, 0.5. The binary parts of the message that the agent received, for example an image, in the order of the request (section 2.4). |

A streamed reply: the tap writes one `exchange` row when the stream ends. `reply` is the complete reply that the adapter joins from the stream. For a stream with part rows and a non-null reply, the reader checks that the recorded bytes give this reply. The audit then compares it with the relay text. If the stream failed (section 4.1), the row has the 2xx status, `reply: null`, `stream` and `error`, and `"v": "0.3"`. A row with a 2xx status and `reply: null` must have `stream`, `error` and `"v": "0.3"`, or `"v": "0.5"` if it has `attachments`.


`stream_part` and `websocket_frame` (0.4) record the bytes and the Unix time `ts` of each part that the tap observes. Both row types have `stream_id` (the tap's id for this exchange), `index` (from 1 in the order of the stream), `base64` (the exact bytes), and `sha256` (the hash of those bytes). An SSE part is the bytes of one read from the response body. It can hold part of an event, an event or more than one event. A WebSocket row holds one full wire frame, including its header and mask if present. It also has `direction` (`to_agent` or `from_agent`), `opcode` and `final` (the FIN bit).

The exchange or unparsed row has the same `stream_id` as its parts and `stream_protocol` (`sse` or `websocket`), also when the turn failed. A WebSocket exchange with a non-null reply also has `stream_adapter` with its `name`, and `message_field` and `reply_field` for the JSON adapter. The `stream` size and hash cover the concatenated SSE body or the payload of the reassembled server text message. `first_part_seconds` is the first observed part time minus `started`, rounded to 3 decimal places and at least 0, or `null` when no part came. For WebSocket, only the first server text frame starts this time. For SSE, the first body bytes count, including a comment.

Each stream has at most [65536 parts and 67108864 bytes (64 MiB)](src/nookku/tap.py) of recorded part data before base64 encoding. Each limit is a chosen value, not a measurement. For WebSocket, both directions count, including frame headers, masks and control frames. A part that would exceed either limit is not recorded or forwarded. The tap stops the exchange with the error `the stream exceeds the recorded part budget` and writes a failure row linked to the parts that fit (section 4.1).

The reader checks part order, hashes, frame fields and links to the exchange or unparsed row. Each part must match the linked row's protocol. For an exchange with a non-null reply, it assembles the response and checks the reply with the adapter. For WebSocket it also checks the recorded client message. For an exchange with `reply: null` or an unparsed row, it does not assemble the messages or check the reply, stream size, stream hash or first part time. The audit still treats the row as an agent error or an unparsed turn. A mismatch makes the tap record invalid. A `stream_part` or `websocket_frame` row must have version `"0.4"`. No other row type can have that version. If a stream stopped before an exchange was written, its observed parts remain in the file. Parts at the end of the file with no linked exchange or unparsed row stay in the record and give no exchange. An orphan part before a later row that is not a part makes the tap record invalid. The reader reports the first such orphan part's line. Old exchange rows with no `stream_id` still use their stored reply. See the [reader cases](conformance/cases/), [toy cases](conformance/streams/toy-replies.json) and [proof](proofs/tap-streams/results.json).

The optional fields `stream_id`, `stream_protocol`, `stream_adapter` and `first_part_seconds` are valid in `exchange` and `unparsed` rows of each version.

In stdio mode, the tap writes these `status` values:

| Agent output | `status` |
|---|---|
| A `reply` line | 200 |
| An `error` line | 500 |
| No line: the agent exited, or the tap stopped it after a timeout | `null` |
| A `reply` or an `error` line with a lone surrogate | `null` |

`unparsed`: a request or a 2xx response that the tap forwarded but that the adapter cannot parse. Fields: `method`, `path`, `error`. The tap forwards this request without change, but the audit cannot check it. In stdio mode, the tap also writes `unparsed` for a request that is not a contract input, for an agent line with the request id that is not a valid contract output, and for a stray agent line (section 4.2). For a stray line, `method` is `STDIO` and `path` is `stdout`.

`model_session` (0.2): a model session of the app that the tap identified during a test (section 7.3). The audit counts these rows and does not match them.

| Field | Type | Meaning |
|---|---|---|
| `harness` | string | `claude-code` or `codex`. |
| `session` | string | The harness session id (Claude Code) or thread id (Codex). |
| `pid` | integer or null | The process that ran the session, or `null` if the tap did not see the process. |
| `inferred` | boolean | `false` if the tap identified the session by its process. `true` if it identified the session by its directory and its time. |
| `originator` | string | Optional. For Codex, the `originator` of the session. |

### 2.2 Relay record

`turn`: one tester message.

| Field | Type | Meaning |
|---|---|---|
| `harness` | string | For example `claude-code` or `codex`. In a scripted test (section 7.10), `script`. For a message of a simulated user (section 7.10), `simulated-user`. For a message that the tester sent on the chat page (section 5), `pane`. |
| `said` | string | The exact text that the tester submitted. |
| `shown` | string or null | The exact text that the relay showed to the tester. `null` if the relay showed no reply. |
| `ok` | boolean | Optional. `true` if `shown` is the agent's reply, `false` if it is an error from the relay. |
| `session` | string | Optional. The harness session id. |
| `attachments` | list | Optional, 0.5. The binary parts of the message that the tester submitted, for example an image, in the order of the message (section 2.4). |

In a test (section 7), the relay record is `relay.jsonl` in the test folder.

`blocked_call`: the relay denied a model tool call that targeted the agent or the tap. Fields: `harness`, `tool`, `detail`. The audit counts these rows and does not match them.

`detail` is the first 300 code points of the JSON text of the tool call. The cut counts code points, not UTF-16 code units, so it never splits a surrogate pair. If the cut text has a lone surrogate, the relay writes its escape text (section 2) in its place. `kit.blocked_detail` uses this rule. The table `detail_cases` in `tests/tables.json` tests it.

### 2.3 Notes record

`note` (0.2): one note of the tester on one turn. The tester writes it on the chat page (section 5).

| Field | Type | Meaning |
|---|---|---|
| `turn` | integer | The number of the turn in `relay.jsonl`, from 1: the Nth `turn` row. |
| `rating` | string or null | `up` (thumbs up), `down` (thumbs down) or `null` (no rating). |
| `comment` | string or null | The text of the comment, or `null`. It has the hash `comment_sha256` (section 2). |

A note has a rating, or a comment that is not empty, or both. `record.note_problem` holds this rule, for the reader and for the page server.

In a test, the notes record is `notes.jsonl` in the test folder. The page server writes it, and no other process writes it. A note does not change `relay.jsonl` or `tap.jsonl`, and the audit does not read `notes.jsonl`. The reader is `record.read_rows` with the kind `notes`, with the error rule of this section. If a turn has more than one note, the last note is the current opinion of the tester. The earlier notes stay in the record.

The page posts a note to `api/note`, with the token path and the checks of a `POST` of the chat page (section 5). The body is a JSON object with `test`, `turn`, `rating` and `comment`. `test` is the id of the test that the page shows. If `test` is not a string, if the body breaks the rule of a note, if the comment has more than 10,000 code points ([`MAX_COMMENT`](src/nookku/notes.py)), or if `test` or the comment has a lone surrogate, the answer is 400. The page server writes the note only if all of these are true:

- a test runs, and its id is `test`. A turn number names a turn only in one test, and the page can still show an earlier test;
- the page server holds `send.lock` (section 5). It takes the lock before its checks and keeps it until the row is written. The end of a test holds the same lock from the tap shutdown to the seal. The hook relay also holds it around each send and its turn row;
- the page server can read `manifest.json` of the test as a JSON object, the manifest has no `ended`, and the test folder has no `audit.json` and no `seal.json`;
- `relay.jsonl` can be read, and it has the turn of the note.

Else the page server writes nothing, and the page shows the reason. Thus no note goes into the folder after the end of the test writes its seal. The seal covers `notes.jsonl` (section 7.4). `api/notes` gives the notes of the running test, else the latest test. `api/notes/<test id>` gives the notes of the test that the dashboard opened, or 404 if no test has this id.

A note is the opinion of the tester, not a finding. The evaluation prompt (section 9.2) tells the model to read `notes.jsonl`, to check each note against the records, and to cite each note as `notes.jsonl:N` in a "Tester notes" table of `report.md`. The prompt tells the model not to report an issue only because of a note. `nookku transcript --trace` reads `notes.jsonl` with the reader of this section. If a line is not valid, the transcript is `Record: INVALID.` with the error (section 9.2), so the model does not judge the app and does not read the notes.

The cases are in [`conformance/notes/`](conformance/notes/).

### 2.4 Attachments

A message can have binary parts, for example an image or a file. This spec calls them attachments. A row does not hold the bytes of an attachment. A row holds a description of each attachment, and the bytes go in a side file next to the record.

`attachments` is a list of 1 or more objects, in the order of the message. Each object has exactly these 3 keys:

| Key | Type | Meaning |
|---|---|---|
| `media_type` | string | The media type of the attachment, for example `image/png`: lower-case, `type/subtype`, with no parameters. |
| `bytes` | integer | The size of the attachment in bytes, 0 or more. |
| `sha256` | string | The SHA-256 of the bytes of the attachment, in lower-case hex. |

**Side file.** The bytes of an attachment are in the file `<stem>.attachments/<sha256>` in the folder of the record. `<stem>` is the name of the record file with no `.jsonl`. Thus the side files of `tap.jsonl` are in `tap.attachments/`, and the side files of `relay.jsonl` are in `relay.attachments/`. Each record has its own side files, because the tap and the relay each write what they saw. The name is the hash, so 2 attachments with the same bytes in one record use one file. A writer writes the side file and flushes it to disk before it writes the row ([`record.write_attachment`](src/nookku/record.py)). A side file that no row names is not a break.

The writer can use an existing side file again if it is a regular file with the expected size and bytes. It opens the file with `O_NOFOLLOW` and checks the file type and size with `fstat` before the read. If the path is a symlink, or the file has a different type, size or content, the writer tries to replace it with a new side file.

**Version 0.5.** An `exchange` row or a `turn` row with `attachments` has `"v": "0.5"`. No other row has this version, and a row with `"v": "0.5"` must have `attachments`. A `"0.5"` row can have each field of a `"0.3"` row, also the fields of a failed stream. A reader of Nookku 0.6.x ignores a field that it does not know, so it does not check the attachments. The new version makes it refuse the row, with an error that names the version. A row with no `attachments` does not change, so each record of an older version stays valid.

**Reader.** The reader (section 2) checks the form of `attachments`: a list of 1 or more objects with the 3 keys and their types. A row that breaks this form is `record_invalid`. The reader does not read the side files, so the trace and the other readers do not need them. The audit checks them (section 3.2, step 8).

**Seal.** The seal covers each file of the test folder and its subfolders (section 7.4). Thus it covers `tap.attachments/` and `relay.attachments/`. A change to a side file after the end of a test breaks the seal.

The harness surfaces that can carry an attachment, and the attachments that the tap captures, are in [docs/reference/attachments.md](docs/reference/attachments.md). The cases are `attachment_*` in [`conformance/cases/`](conformance/cases/).

### 2.5 Structured input

Only a scripted test can send structured input (sections 6 and 7.10). The tap exchange and the relay turn each have `structured_input: true`, and their `input` or `said` is the canonical JSON text of the input object. The usual SHA-256 covers that text. A row with version `0.6` must have this key and valid canonical input text. Only an exchange or a turn can have this key, and such a turn has `harness: script`. An exchange row has no harness, so its reader cannot check this. A structured row has no attachments or stream fields. An earlier reader refuses the row for its version.

For the audit of structured input (section 3.2), both the type of input (text or structured) and its bytes must match. An equal string sent as text does not match a structured input. A changed input type gives `altered_input` or `script_mismatch` as applicable, with the expected and actual type. A type change does not need a byte difference.

## 3. Audit

### 3.1 Validity

The audit stops with exit code 2 and does not report breaks if one of these conditions occurs:

- `record_missing`: a record file does not exist or cannot be read.
- `record_invalid`: a line is not a JSON object, has a wrong `v` or an unknown `type`, has a missing or wrongly typed field, has `attachments` that break the form of section 2.4, has a hash that does not match its text, has a `reply` that does not agree with its `status` (section 2.1), or has a lone surrogate or a `NaN`, `Infinity` or `-Infinity` value (section 2).
- `tap_unparsed`: the tap record has an `unparsed` row. The audit cannot check that exchange.

With a script (section 7.10), a script file that cannot be read is `record_missing`, and a script that breaks the rule of its form is `record_invalid`. Each has `"record": "script"`.

The other readers of a record use the same `record_invalid` rule (section 2).

The report names each check that it skipped.

### 3.2 Matching

The audit compares text byte for byte. It does not normalize whitespace, line endings or Unicode.

1. **Anchors.** The anchors are a longest common subsequence of the `said` texts and the `input` texts. The audit builds it in file order, from the first turn and the first exchange:
   - If the current turn and exchange have the same text, and a match keeps the subsequence longest, match them.
   - If not, and a skip of the current turn keeps the subsequence longest, skip the turn.
   - If not, skip the exchange.
2. **Reorder.** A turn without an anchor and an unmatched exchange with the same text are a pair, in file order. Each pair is an `out_of_order` break.
3. **Copies.** An unmatched exchange whose `input` equals the `said` of some turn is a `duplicate_send` break.
4. **Changes.** Between two adjacent anchors (or before the first or after the last), pair the remaining turns and exchanges in file order. Each pair is an `altered_input` break.
5. **Leftovers.** A remaining exchange is an `injected_input` break. A remaining turn is a `not_delivered` break.
6. **Replies.** For each pair from steps 1, 2 and 4:
   - If the exchange `reply` is `null` (the status is not 2xx or is `null`, or the stream failed), the audit adds an `agent_error` note and does not check the reply.
   - If `shown` is `null`, it is an `unshown_reply` break.
   - If `shown` is not equal to `reply`, it is an `altered_reply` break.
7. **Script.** Only with a script (section 7.10). Turn n of the relay record must have the harness `script` and a `said` equal to message n of the script, byte for byte. Each turn that breaks this rule is a `script_mismatch` break. Each turn after the last message and each message after the last turn is also a `script_mismatch` break. The evidence has `script_message`, the 1-based index of the message or `null`. For a changed text, it also has the first difference. For a turn with another harness or with no message, it has `harness`.
8. **Attachments** (section 2.4).
   - For each pair from steps 1, 2 and 4, the audit compares attachment n of the turn with attachment n of the exchange. The 3 keys must be equal. If they are not equal, it is an `altered_attachment` break. An attachment of the turn with no attachment n in the exchange is a `missing_attachment` break. An attachment of the exchange with no attachment n in the turn is an `extra_attachment` break.
   - For each attachment of each row of the 2 records, the audit opens its side file with `O_NOFOLLOW`. It reads the file only if `fstat` shows a regular file with the size in the row. A symlink, a file of a different type or size, or a change of size during the read is an `altered_attachment_file` break. If the read gives a different SHA-256, it is also an `altered_attachment_file` break. If the file does not exist or another error stops the read, it is a `missing_attachment_file` break. The break has the line of its record and `null` for the other record.
   - The evidence has `attachment`, the 1-based index of the attachment, and `detail`, a text that names the attachment and each difference. `nookku audit` prints `detail` after the break. For a side file, it also has `record` (`tap` or `relay`), `file` (its path from the folder of the record), `actual_sha256` and `actual_bytes`. Each value that the audit did not get is `null`.

### 3.3 Break classes

| Class | Meaning |
|---|---|
| `altered_input` | The agent received a message that is different from the message that the tester typed at that position. |
| `injected_input` | The agent received a message that the tester did not type. |
| `duplicate_send` | The agent received a copy of a tester message more times than the tester typed it. |
| `out_of_order` | The agent received a tester message at a different position. |
| `not_delivered` | The tester typed a message, and the agent did not receive it. |
| `altered_reply` | The tester saw a reply that is different from the reply that the agent sent. |
| `unshown_reply` | The relay did not show the agent's reply. |
| `altered_attachment` | A binary part that the agent received is different from the part that the tester sent at that position. |
| `missing_attachment` | The tester sent a binary part, and the agent did not receive it. |
| `extra_attachment` | The agent received a binary part that the tester did not send. |
| `missing_attachment_file` | A record names a binary part, and its side file does not exist or cannot be read. |
| `altered_attachment_file` | A side file is a symlink or a different type of file, or its size or SHA-256 differs from the value in its row. |
| `script_mismatch` | In a scripted test, a turn is not the script message at its position, or the counts of turns and messages differ. |

Each break has `relay_line` and `tap_line` (1-based line numbers, or `null`) and `evidence`. For a changed text, the evidence gives the index of the first different character and a short excerpt of each side.

The audit counts `blocked_call` rows and `model_session` rows. It does not match them.

### 3.4 Exit codes

| Code | Meaning |
|---|---|
| 0 | The records are valid and have no break. |
| 1 | The records are valid and have one or more breaks. |
| 2 | A record is missing or invalid, or the tap has an unparsed exchange. |

## 4. Tap

### 4.1 HTTP mode

- The tap forwards the method, path, query, headers and body without change. It does not forward hop-by-hop headers and `Host`. It replaces `Accept-Encoding` with `identity`, so that the agent sends a body that the adapter can read.
- The tap returns the agent's status, headers and body without change, except hop-by-hop headers and `Content-Length`.
- **Request limits.** Before it reads the body, the tap checks `Content-Length` against [16 MiB](src/nookku/websocket.py), the WebSocket message limit. A length above the limit or below zero gets status 413, also for a request with `Expect: 100-continue`. After it sends the refusal for a body above the limit, the tap reads and drops the body for up to [1 second and 4 times the body limit](src/nookku/tap.py), so that a caller still sending the body can read the refusal. A request with `Transfer-Encoding` gets status 411. A length that is not valid or a body that stops before its stated length gets status 400.
- The `openai` adapter has a limit of [16 image attachments and 8 MiB of decoded attachment bytes](src/nookku/adapters.py) per request. These limits apply to the image parts of the last user message. Each image counts, also if two images have the same bytes. The tap checks the total decoded size and the count before it writes a side file. If the request exceeds either limit, the tap returns status 413. The limits also apply to a request that the adapter cannot parse, for example a request with 2 text parts. Each `image_url` part counts, and the decoded size counts each part with a valid `data:` URL. Thus an unparsed request above a limit also gets status 413, and the tap does not connect to the agent.
- If one of these checks refuses a request, the tap closes the caller's connection, sends nothing to the agent and writes no row or side file.
- If the tap cannot reach the agent, it returns status 502 and writes an `exchange` row with `status: null`.
- If the tap gets no full response from the agent in 240 seconds, it closes the connection. The 240 seconds is one deadline for the connection, the headers and the body. It returns status 504 and writes an `exchange` row with `status: null`, and the timeout in `error`. For a stream, the tap already sent the status, so it writes an `exchange` row with `reply: null` and the timeout in `error`, and closes the connection.
- The tap writes rows only for `POST` requests that the adapter accepts. With an `http://` or `https://` agent, it forwards other requests without a row. With a `ws://` or `wss://` agent, it returns status 405 for a request that the adapter does not accept. It sends nothing to the agent and writes no row.
- **Response limit.** The HTTP tap reads a body that is not an SSE stream in bounded parts. The limit is [64 MiB (`RESPONSE_BYTES`)](src/nookku/tap.py) on each route. If the declared body length is above the limit, the tap refuses the body before it reads it. If the body has no known length, the tap stops at the first byte above the limit. It returns [status 502](src/nookku/tap.py). For a request with a message that the adapter could read, the tap writes an `exchange` row with `status: null`, `reply: null` and the reason in `error`. The audit gives an `agent_error` note. If the adapter accepts the route but cannot read the request, the tap writes an `unparsed` row with the reasons.
- **Streams.** A response is a stream if its `Content-Type` is `text/event-stream` (SSE). The tap sends each part of a stream to the caller when the part comes, without change. It sends the status and the headers first. If the agent gives a `Content-Length`, the tap keeps it. If not, the tap sends the body with `Transfer-Encoding: chunked`.
- On a route that the adapter accepts, the tap writes a `stream_part` row for each observed part before it forwards that part (section 2.1). When the stream ends, the tap writes the `exchange` or `unparsed` row with the `stream_id` and `stream_protocol` of its parts, also on a failure, then ends the response to the caller. The adapter reads the complete body. On other routes, the tap forwards each part and drops its copy.
- If the recorded parts exceed a stream budget (section 2.1), the tap stops reading and writes the linked failure row with `reply: null` and the error `the stream exceeds the recorded part budget`, or a linked `unparsed` row if the request could not be parsed. It closes the caller's connection with an incomplete body. It sends no end of a chunked body.
- If the agent stops during the body, also before the end that its `Content-Length` gives, the stream failed. The row gets the error `the stream from the agent stopped: <reason>` or `the stream from the agent stopped after <n> of <length> bytes`. The tap then closes the connection to the caller, so the caller also gets an incomplete body.
- If the caller goes away, the tap reads the rest of a recorded stream for the record.
- If the tap cannot write the row of a response that is not a stream, it writes the record path and the error to stderr. It returns status 502 and not the agent's response, with the body `{"error": "nookku tap: cannot write the record <name>. The error output of the tap gives the cause."}`. `<name>` is the file name of the record. The body gives no path and no OS error, because a caller can be on another computer (`--listen`). This also applies to the row of an agent that is unreachable or sends no response in time. Thus the caller gets the agent's response only after its row is in the record.
- If the tap cannot write the row of a stream, it writes the error to stderr and closes the connection to the caller. It does not send the end of a chunked body. With a `Content-Length`, the tap holds the last byte of the body until the row is in the record, so it does not send that byte. Thus the caller can see that the response is not complete. It does not send a second status, and it does not write a second row.
- If the message that the adapter extracts has a lone surrogate (section 2), the tap writes an `unparsed` row. It still forwards the request without change.
- If the reply of a 2xx response has a lone surrogate, the tap returns status 502 and not the agent's response. It writes an `exchange` row with `status: null`, `reply: null` and an `error` that names the lone surrogate.
- **No token, Origin or Content-Type checks.** The tap in HTTP mode checks no token, no `Origin` and no `Content-Type`, because a token changes the forwarded request, and the other checks stop clients of the app. The callers of this tap are the app's own clients, and the tap forwards their requests without change. A token header would go to the agent, or the tap would remove it, and both change the forwarded request. If the tap refused an `Origin` header, a browser client of the app could not use the tap. If it refused other types, an agent that reads another type could not use it. Thus a web page in the tester's browser can send a request through this tap, the same as to the agent itself. The stdio tap of a test has these checks (section 4.2).

#### Adapters

- **`json`:** the input is at a field path in the request body, and the reply is at a field path in the response body. The defaults are `text` and `reply`. A path uses dots, and a list index is a number, for example `choices.0.message.content`. The `json` adapter does not read a stream. For a 2xx stream, the tap writes an `unparsed` row.
- **`openai`:** for a `POST` to a path that ends in `/chat/completions`. The input is the `content` of the last message with role `user`. The content must be a string, or a list with exactly one part of type `text` and 0 or more parts of type `image_url`. The `url` of each `image_url` part must be a `data:` URL with a media type and `;base64,`, for example `data:image/png;base64,iVBORw0K...`, with no other parameter. The tap writes the media type in lower case. The tap decodes each image, writes its side file and gives the exchange its `attachments` (section 2.4). An image with another URL, or with base64 that is not valid, makes the request `unparsed`. The reply is `choices.0.message.content`. The request can have `"stream": true`. The tap forwards it without change. The relay sends `"stream": true` only with the option `openai_stream` (section 5).

The `openai` adapter reads a 2xx stream with these rules:

- It reads the SSE events with the rules of the WHATWG HTML standard. A line end is `\r\n`, `\n` or `\r`. A line that starts with `:` is a comment. A blank line ends an event, and the data lines of an event are joined with `\n`. The last event does not need a blank line after it.
- Each event, until the event with the data `[DONE]`, is a chunk: a JSON object.
- The reply is the `choices[].delta.content` texts of the choice with `index` 0, joined in the order of the stream. A chunk can end in the middle of a UTF-16 surrogate pair, so the adapter joins each pair of surrogates into one character after the join. A choice without `index` is choice 0. A chunk with an empty `choices` list, for example a `usage` chunk, adds no text. The adapter ignores other fields of a chunk.
- The stream failed if one of these conditions occurs. The row then gets `reply: null` and the reason in `error`:
  - **Ended early:** the stream has no `[DONE]` event.
  - **Error:** an event has the name `error`, or a chunk has an `error` that is not `null`.
  - **Malformed chunk:** the body is not UTF-8, a chunk is not a JSON object, `choices` is not a list, a choice has no `delta` object, or a `delta.content` is not a string or `null`.
  - **Event after the end:** an event comes after `[DONE]`.
  - **Lone surrogate:** the joined reply has a surrogate that is not part of a pair (section 2). The error names the code point and its character number, for example `the stream reply has a lone surrogate U+D83D at character 4`.
- If the stream did not fail, but no chunk has a `delta.content` text, the tap writes an `unparsed` row. A response that is not a stream with a `null` content gets the same row.

Each adapter maps onto the agent contract (section 6):

| Contract field | `json` adapter | `openai` adapter |
|---|---|---|
| `message` | the request field at the message path | the last `user` message |
| `history` | not sent | the earlier `user` and `assistant` messages |
| `session` | not sent | not sent |
| `reply` | the response field at the reply path | `choices.0.message.content`, or the joined `delta.content` texts of a stream |
| `error` | a status that is not 2xx | a status that is not 2xx |


**WebSocket upstream.** With a `ws://` or `wss://` agent URL, the HTTP tap makes a WebSocket upgrade to the agent on the forwarded path. The default port is 80 for `ws` and 443 for `wss` ([`Tap`](src/nookku/tap.py)). The relay still sends an HTTP POST. The tap sends that body as one text message, with the [WebSocket frame format](https://www.rfc-editor.org/rfc/rfc6455.html), and waits for one complete server text message. The HTTP caller gets the reply payload with no change. The tap checks the upgrade and the frame boundaries. It accepts no extensions or subprotocols. This path uses a new WebSocket connection per turn.

- The HTTP request limits above also apply on this path. A reply text message above [16 MiB](src/nookku/websocket.py) is a WebSocket failure.
- After a full reply, the tap sends a close frame and waits at most [1 second](src/nookku/websocket.py) for the agent's close. It answers each ping with a pong of the same payload, also during this wait, until it receives a close frame. It records these control frames. A further data frame during this wait is a failure: the turn permits only one server text message. The tap then returns status 502, even though it received a full reply. A read timeout, socket read error or unreadable frame during this close wait ends the wait and keeps the full reply, unless the turn's deadline expired.
- A connection, upgrade, request encoding or frame failure before the full reply gets status 502. A close before a full reply also gets status 502. If the turn's deadline expires, the tap returns status 504. These statuses come from the tap, not the agent.
- For a WebSocket failure or deadline expiry, the tap writes an `exchange` row with `status: null`, `reply: null` and the reason in `error`, if the adapter extracted the request message. Otherwise it writes an `unparsed` row with the method, path and request parse error, or the failure reason. Each observed frame that fits the stream budgets stays in the record. If a frame exceeds either budget (section 2.1), the error is `the stream exceeds the recorded part budget`. The tap stops the exchange and returns status 502 without the agent's reply, also during the close wait. Each failure row has the `stream_id` and `stream_protocol` of its frames. The reader checks the frames without assembling a reply (section 2.1).
- If a full reply cannot be parsed by the adapter, the tap writes an `unparsed` row and returns the payload with status 200. If the parsed reply has a lone surrogate, it writes an `unparsed` row and returns status 502. If only the request message could not be parsed, it writes an `unparsed` row and returns the full reply payload with status 200. These rows also have the `stream_id` and `stream_protocol` of their frames.

### 4.2 Stdio mode

`nookku tap --cmd -- <command>` starts the command as the agent and talks to it with the agent contract (section 6). The tap listens on a local HTTP endpoint, the same as in HTTP mode. The relay posts each contract input line to it.

- The tap starts the agent in its own process group, with the test root as its working directory. The agent's stderr goes to `app.log` in the test folder.
- **Token.** The tap has a random token of 32 bytes, as URL-safe base64 text. A test writes it to `current.json` as `tap_token`, next to `tap_url`, and only the owner can read that file (mode `0600`). A relay sends the token in the header `X-Nookku-Token` with each `POST`. `nookku start --json` and `nookku status --json` do not print the token. `nookku tap --cmd` takes the token from the variable `NOOKKU_TAP_TOKEN`, which must have 43 characters or more. If the variable has no value, the tap makes a token and writes it to stderr.
- **Refusals.** The tap refuses a `POST` with no `X-Nookku-Token` header, with a wrong token or with two such headers. It also refuses a `POST` with an `Origin` header, and a `POST` with a `Content-Type` that is not `application/json`. The tap ignores the parameters of the type, for example `; charset=utf-8`. For each refusal, the tap returns status 403 with a body `{"error": "nookku tap: <reason>"}`, and closes the connection. It writes no row and sends nothing to the agent. Thus a web page in the tester's browser cannot put a message into the test. The page does not know the token. A browser sends `Origin` with each cross-site `POST`. A request with the token header needs a preflight `OPTIONS`, and the tap refuses it with 405. The case is `requests_not_from_a_relay_are_refused` in [`conformance/contract/`](conformance/contract/).
- The tap accepts a `POST` with a body that is a valid contract input on one line: no `\n` and no `\r` bytes. It writes the body to the agent's stdin without change, then one `\n`. If the body is not valid, the tap returns status 400, writes an `unparsed` row and does not send the body.
- If the `message` of an input has a lone surrogate (section 2), the tap returns status 400, writes an `unparsed` row and does not send the body.
- The tap sends one request at a time, with the 1 exception of a second message (below). It reads lines from the agent's stdout until it gets a JSON object with the request `id`. That line is the reply line.
- **Second message.** A `POST` with the header `X-Nookku-During` can be a second message. The value of the header is the request `id` of the other request: the message before it. Only a scripted test sends the header (section 7.10). If the agent did not get the line of the other request, the tap first waits for it, for 10 seconds at most. The limit is a chosen value. Then the `POST` is a second message only if the tap did not get the reply line of the other request. The tap writes the body to the agent's stdin at once, during the turn of the other request, and `started` of its row is that time. The tap does the check, and takes the time of the write, in one step with the read of each reply line. The write itself comes after that step, so a full stdin pipe does not stop the read of a reply line or its timeout. Thus `started` is before the time when the tap got the reply line of the other request, and before the `ts` of its row. The time when the tap got that reply line decides if the `POST` came during the turn. The time of the row write does not decide it. The tap then waits for the end of the other request, and it writes the row of the second message after the row of that request. Thus the rows of the tap record are in the order of the sends, and the audit pairs them with the turns as for each other test (section 3.2). The tap gives the response of the second message after the response of the other request.
  - A reply line for the `id` of the second message is not a stray line. If it comes during the turn of the other request, the tap keeps it with its time, and the row of the second message has that time in `replied` (section 2.1). Only the first such line is the reply line.
  - The timeout of the second message counts from the time when the tap wrote its body. If the other request ends with a timeout, the tap stopped the agent, and the row of the second message has `status: null`.
  - If the tap got the reply line of the other request before that step, or the agent did not get the other request in 10 seconds, the header changes nothing. A `POST` with no header during a turn waits for the end of that turn, and then the agent gets its body.
- A line that is not a JSON object, or has no `id`, or has a different `id`, is a stray line. The tap writes an `unparsed` row for it and waits for the reply line.
- If the reply line is a valid output, the tap returns status 200 for a `reply` and 500 for an `error`, with the line as the body. It writes an `exchange` row. For an `error` line, the row's `error` is the agent's error text.
- If the reply line is not valid, the tap returns status 502 and writes an `unparsed` row.
- If the `reply` or the `error` of an output has a lone surrogate, the tap returns status 502. It writes an `exchange` row with `status: null`, `reply: null` and an `error` that names the lone surrogate.
- If the agent sends no reply line in 240 seconds after the request, the tap stops the agent's process group. It returns status 504 and writes an `exchange` row with `status: null`.
- If the tap got stray lines for that request before the timeout, the error text of the row and of the 504 body gives the number of stray lines, the request `id`, and the first 80 bytes of the first stray line. It also gives the fix: use `nookku.agent.serve()` or write logs to stderr.
- If the agent exits, the tap returns status 502 and writes an `exchange` row with `status: null` and the exit code in `error`.
- **Children of the agent.** When the tap finds that the agent exited, for any reason, it sends SIGKILL to the agent's process group. Thus a child that the agent did not stop also stops. The tap sends the signal before it reaps the agent. Until then, the OS cannot give the pid of the agent, which is the group id, to a new process. A child that makes its own session or its own process group is not in the group, and the tap does not stop it. An agent that starts such a child must stop it.
- The tap does not restart the agent. After a crash or a timeout, it answers each later request with the same error. The error body includes the last 20 lines of `app.log`.
- Before each request, the tap reads each line that waits on stdout. Each such line is a stray line.
- At the end of a test, after the agent stops, the tap reads each line that the agent wrote after its last reply. Each such line is a stray line too.
- If the tap cannot write a row of a request, it uses the rule of section 4.1. It writes the record path and the error to stderr. It returns status 502 with the body `{"error": "nookku tap: cannot write the record <name>. The error output of the tap gives the cause."}`, and not the agent's reply line. It writes no other row for that request.
- If the tap cannot write the row of a stray line that waits before a request, it does not send the request to the agent. If it cannot write the row of a stray line during a request, it still reads the reply line, so that the next request does not get it as a stray line.
- If the tap cannot write a stray row at the end of a test, it writes the error to stderr and does not write the other stray rows. No caller waits for these rows, so the end of the test continues.

In untrusted entry mode, the bridge proves the stop of the entry account before it closes the tap (section 7.15). The tap sends no signal to the entry, also after a timeout or an exit of the entry. After a timeout, it returns status 504 and writes the same row, and it sends no later request to the entry. The processes of the entry can continue until the end of the test. Then the bridge stops each process of the account. The entry has no tap token. The runner gives the entry a pipe for stderr. A bridge thread writes the first 1 MiB of stderr to `app.log` and adds one line if it cuts the log. It continues to read after the limit. The entry gets no descriptor for the file. After a proven stop, the thread ends before the seal. If the stop is not proven, the end does not wait for the pipe to close.

`app.log` is entry-supplied text. The tap discards stray lines. If the entry exits, sends no reply in time or sends a line that is not a valid reply, the tap uses fixed error text and the exit code if it has one. Text from `app.log` and from stray lines goes into no tap row, error body, finding or input of `outside_failures`. An error reply (section 6) is an answer of the agent. The tap records it and passes it on with no change, as in the normal mode, and it is not an input of `outside_failures`. On an early exit or a failed turn, the bridge prints the exit code if known and the last 20 lines of `app.log`, labeled as text from the entry. It limits each line and shows control characters and bidirectional format characters as escapes. These lines go to stderr. JSON output stays on stdout.

### 4.3 Timeouts

Each timeout on the relay path ends before the next one, so that each part gets an answer and the relay can still block the prompt.

| Order | Timeout | Seconds |
|---|---|---|
| 1 | The agent timeout of the tap, the same in HTTP mode and stdio mode | [240](src/nookku/stdio.py#L29) |
| 2 | The tap answers the relay, at most 5 seconds after the agent timeout | [245](tests/test_timeouts.py#L21) |
| 3 | The relay waits for the tap of a test (section 7) | [270](src/nookku/state.py#L23) |
| 3 | The relay waits for the tap of section 4.1 | [280](src/nookku/kit.py#L33) |
| 4 | The harness stops the `UserPromptSubmit` hook | [300](src/nookku/kit.py#L36) |

Each number links to its constant. The 5 seconds of order 2 is the `ANSWER` limit of the test. The plugin and the project hooks run the same hook, so they have the same timeouts. The test [`tests/test_timeouts.py`](tests/test_timeouts.py) checks this order, and it measures the 504 of a slow agent and of an agent that sends a byte at a time.

## 5. Relays

The relay is one command, `nookku hook`, with one set of rules in Python ([ADR 0001](docs/contributing/adr/0001-one-core-one-plugin.md)). It reads a hook event of Claude Code or Codex on stdin, in the classic command hook format that both harnesses share, and `--harness` names the harness. The relay has 2 forms, with the same 2 command hooks (`kit.HOOK_EVENTS`):

- **The plugin**, `plugins/nookku`, for Claude Code and Codex. Its hooks run `plugins/nookku/hooks/nookku-hook.sh`, which runs `nookku hook` from `PATH`. In Claude Code, function hooks add a display layer: `/nookku`, a status line and a pane. The display layer holds one rule, the drop of a prompt with an attachment (below). Each text that it shows is the output of the `nookku` command.
- **The project hooks**, which `nookku init claude-code` or `nookku init codex` writes into one project. They run `nookku hook --root <root>` with the Python and library folder of the install, in isolated mode.

Nookku uses the same isolated start for the bridge, the MCP stdio proxy and the chat page that a test starts. Each child loads the Nookku package of its parent and omits the current folder and the user site from the Python import path.

The rules below apply to both forms. They control the main model turn. A hook does not control each separate model request of the harness.

**Chat page.** `nookku chat` serves a local web page where the tester talks to the agent of a running test. The page is a third form of the relay for the messages of a test, next to the plugin and the project hooks. The relay in the harness chat stays, for example over SSH, in CI and in `codex exec`.

`nookku page` is the old name of `nookku chat` (#394). For one release, it runs the same command and prints one line on stderr: the name changes to `nookku chat`, and `nookku page` goes away in a later release. Each rule of this section for `nookku chat` applies to both names.

- The page server sends each message with the relay function of the hook (`state.send`), with the tap token (section 4.2), and writes a `turn` row with `"harness": "pane"` and no `session` to `relay.jsonl`. The tap record and the audit do not change. The message never enters the harness, so the harness model cannot see it. A browser cannot post to the tap itself, because the tap refuses a request with `Origin`.
- The page server uses the prompt rules of the hook (`kit.prompt_refusal`) before it sends, so the page and the hook give the same result for each message: it refuses a message with a lone surrogate and a near-miss control prompt. It also refuses an exact control prompt with `nookku: the page does not run control prompts. Type <prompt> in the harness. Nothing was sent.` The body of a send must be a JSON object with the text `said`, else the answer is 400. The page server writes no turn for a refused message.
- **No test.** If no test runs, the page server sends nothing, writes no turn, and the page shows `nookku: no test runs. Start one in the harness with: nookku start. Nothing was sent.`
- **Relay mode and scripted tests.** The page server sends only if relay mode is on and the test is not a scripted test (manifest `script` is not null). Else it sends nothing, writes no turn, and the page shows the reason.
- **End of the test.** `nookku end` switches relay mode off before it stops the test, so the page sends nothing after the end begins. A page send and the end of a test share the lock `send.lock` in the state folder (`flock`). A page send holds it from its checks to its turn row. The hook relay also holds it from its closed check (`state.closed`) to its turn row, so a prompt during the end appends no turn to a sealed record. The bridge takes it before it stops the tap, and keeps it until the seal is written and `current.json` is removed. If `nookku end` kills the bridge, `finish_stopped` takes it before it writes `ended`, and keeps it until the seal. Thus the end waits for a send that is in progress, and a later send sees the closed test. The page server sends nothing if it cannot read `manifest.json` of the test as a JSON object. The page server also sends nothing if the manifest has `ended`, or the test folder has `audit.json` or `seal.json`. After a send, it writes the turn only if the folder still has no `audit.json`, no `seal.json` and no `ended`. Else the page shows the reply or the error, and the page server writes nothing into the sealed folder.
- **End from the page.** While the shown test runs, the page shows an "End test" button (#391). A click shows a confirm in the page, not a browser dialog. The confirm posts `{"test": <id of the shown test>}` to `api/end`, with the checks of `api/send`: the token or the session, the page key, `Host`, `Origin` and the JSON `Content-Type`. A body with no text `test`, or a `test` with a NUL or a lone surrogate, gets 400. The page server ends the test only if `current.json` names a test with this id, and the test is not a scripted test and not a test of `nookku check`. Else it answers `{"ended": false, "error": <text>}` and changes nothing. The end has the steps of `nookku end` in a shell: relay mode goes off, then `bridge.end` stops the bridge, with the id of the test, so it ends no other test. If another process ends the test and a new test starts between the check and `bridge.end`, the page ends nothing, sets relay mode on again for the new test, and answers with the error of a wrong test id. If another process ends the test and no new test starts, the manifest of the test has `ended`, so the page answers `{"ended": true, "text": <end text>}`. The page sends the id of the test that the confirm was for. If the page shows another test when the tester confirms, the page sends nothing. The bridge writes the trace, the audit and the seal. The page server starts no evaluation and does not stop. The answer is `{"ended": true, "text": <end text>}`. The rule for a send in progress: the page server serves one page send at a time, with a lock of the server. If a page send holds this lock, the end does not wait: it answers 409 with `{"ended": false, "error": ...}`, and the tester ends the test after the reply. The end holds this lock while it waits for the bridge, so a send of the page after the end waits for it and then finds no running test. A send of the harness can run: the bridge waits for it with `send.lock`, as for `nookku end` in a shell. The model has no page key, so it cannot call `api/end`. The guard also denies a model tool call to the port of the page (see "Deny addresses").
- **Fail closed.** If the page server cannot send the message, the page shows the error, and the turn has the error as `shown` with `ok: false`, as in the hook. No message goes to a model.
- The page server sends one message at a time. The page shows the turns of the running test, else of the latest test, with the start and the end of the test, and it shows each new turn. It puts each text in the page as text or as DOM nodes, never as HTML.
- **Replies.** The page shows a reply with `ok: true` as Markdown (#347): headings, emphasis, lists, links, tables, block quotes, inline code and fenced code. The renderer `page/render.js` makes DOM nodes with `createElement` and `createTextNode`, from a fixed list of tags and attributes. It never parses HTML, so HTML in a reply shows as text. A link goes only to an `http:`, `https:` or `mailto:` URL. Other links show as text. An `http:` or `https:` URL to a loopback host (`localhost`, a name that ends in `.localhost`, `127.0.0.0/8`, `0.0.0.0`, `[::1]`, `[::]` or an IPv4-mapped form of these, in any form that the URL parser makes normal) shows as text, not as a link or a media source, because a click would send the session cookie to another port of the page host (see "Session"). A fence with the language `mermaid` or `vega-lite` shows as code. The button "Text" shows the exact text of the reply. The page does not change the record.
- **Media.** The page shows an image or a video that a reply names with Markdown, as an `https:` URL, a `data:` URI of an image or a video, or a file path. The page loads a file of an `https:` URL only after a click on its "Load" button, which shows the URL, so that reading a reply does not call a server that the agent chose. The page shows an SVG only in an `iframe` with an empty `sandbox`. The page asks for a file at `files/<path>` of the page, with the path as one encoded part. If the dashboard opened the page of a test, the page adds the query `?test=<test id>`, with the id encoded (#398). Only a `files/` route takes a query, and the query must be exactly one `test` with an id that is not empty. Else the answer is 400. The id must be the name of a folder in the test folders that is not a symlink, and the real path of the folder must have the same name. Else the answer is 404. The server then uses the real path of that folder, from this check, as the shown test folder. The walk opens the test folder with `O_NOFOLLOW`. For a test folder outside the project, the walk starts at the root of the file system, and opens each folder of the real path with `O_NOFOLLOW`. Thus a change of the folder or of a folder above it to a symlink after the check gives no file. An `img`, a `video` or an `iframe` cannot send the page key (see "Session"), so the page script gets the file with `fetch` and the key, and gives the element a `blob:` URL of the bytes. The page keeps each such file until the tab closes. Thus it loads a file only if its `Content-Length` is at most 32 MiB, and only while all its files together stay at most 128 MiB. These limits are design values. Else the element shows that the file is larger than the limit of the page. A relative path starts at the project root. A path that starts with 2 slashes or backslashes is a network path or a device path on Windows, and a check of it sends the credentials of the person to that host. Thus the page shows it as text, and the server refuses it before any check of the path. The server sends the file only if its real path, after each symlink, is a file in the project or in the shown test folder, and not in the state folder outside the shown test folder. The server opens each part of the checked real path relative to the descriptor of the folder before it, from the project root or the test folder, and follows no symlink (`O_NOFOLLOW` with `dir_fd`). On a system with no `dir_fd` (Windows), this walk is not possible, so the server refuses each file. Thus a change of the path after the check cannot give another file. The file must have an image, video or SVG type of `MEDIA` in `page.py`. Else the answer is 404. The server accepts one byte range. A file answer has the header `Content-Security-Policy: default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox` and `X-Frame-Options: SAMEORIGIN`, so it runs no script, also in its own tab.
- **Open.** For a file path that the page cannot show, the page shows an "Open" button. A click posts `{"path": <path>}` to `api/open` of the page, with the checks of a send. It accepts only a file of the rule of "Media", with the same check of the open file, and with a type of `OPEN_TYPES` in `page.py`. The server copies the open file to a new private folder in the temporary folder of the system, and opens the copy with the system app (`open`, `xdg-open` or `os.startfile`), with its absolute path. If the system app does not start, the server removes the copy at once. Else the server removes the private folders when it stops. The list has no program, no script, no HTML and no SVG. Else the answer is 403 and the server opens nothing.
- **Trace steps.** Under each reply, the page shows the time of the turn and its trace rows (section 8), collapsed by default (#353). The page server pairs each `turn` of `relay.jsonl` with an `exchange` of `tap.jsonl` by the pairs of the audit (section 3.2, steps 1, 2 and 4), and gives the turn the trace rows of that exchange (section 8.3). The time of a turn is from `started` to `ts` of its exchange. A turn with no pair, or an exchange with no `started`, has no time. If the manifest has `ended` and `trace.jsonl` is newer than the manifest (the end writes `ended` before it builds the trace), the rows come from `trace.jsonl`, read as the evaluation reads it (split on `\n` only, and stop at a line that is not a JSON object). Else, for example during a test, for a test that stopped with no end, or after an end whose build failed, the page server reads them from `otel.jsonl`, `backend.jsonl` and `model_api.jsonl` with the readers of section 8.4, so the rows of the harness session files show only after the end. While a message waits for its reply, the page shows the rows after the last exchange under that message. The page asks `api/trace` (the shown test) or `api/trace/<test id>` each second, so a new row shows during the test. The server reads only the files of the test folder. The page puts each field of a row in with `textContent`, never as HTML. If `tap.jsonl` is not valid, the answer has the error of the reader and no rows.
- **Dashboard.** The page `dashboard.html` shows one row for each test folder of the project. A sealed refusal record (section 7.8) is not a test folder, so it has no row. A row shows the test id, the start time, the state, the count of turns in `relay.jsonl`, the count of breaks in `audit.json`, the count of findings in `findings.json` and the seal state. The state is `running` (the test of `current.json`, if its bridge runs), `ended` (the manifest has `ended`), `stopped` (no `ended`) or `unknown` (the manifest cannot be read). A missing file gives no count. A file that cannot be read gives no count and a problem text in the row. An audit with exit code 2 gives no count of breaks (section 3.1). The seal state is `intact`, `broken` or `none`, with the rule of `nookku verify` (section 7.4). If a file of the test cannot be read, the seal state is `unknown`, and the row has a problem text. A start or end time that is not a finite number gives no time and a problem text. One damaged test thus changes only its own row. A running test has the seal state `none`. The server applies the filters and the sort: `api/tests/<state>/<has>/<order>`, where `<state>` is `all` or a state, `<has>` is `all`, `break` or `finding`, and `<order>` is `newest` or `oldest` (by the start time). A click on a row opens the chat page of that test, with `#<test id>`. The chat page then shows that test from `api/turns/<test id>`. It sends only if that test runs, so the page of a test that ended is read-only. Each send of the page has `test`, the id of the test that the page shows. The page server checks it under the send lock. If it is not the id of the running test, the server sends nothing, writes no turn, and the page shows `nookku: the page shows test <id>, but the running test is <id>. Open the running test on the page. Nothing was sent.` Thus a message never goes to a test that started after the last poll of the page. The server finds a test only by the name of a test folder, so a path from the request never leaves the test folders. An unknown test id or filter gets 404. The dashboard reads only the files of the test folders and the seal copies. It changes no file, and it does not remove a stale `current.json`. It uses the same token, `Host` and `Origin` checks and the same headers as the chat page.
- **Export.** `nookku export [TEST]` writes one HTML file of a test (#354). The "Export" button of the chat page gets the same file from `/p/s/api/export/<test id>` with `fetch` and the page key, as an attachment, with the checks and headers of the page, and saves it from a `blob:` URL. The server finds the test only by the name of a test folder. The file holds the CSS, the scripts (`page/render.js` and `page/export.js`) and the data inline, with no page token and no page URL. It shows the turns of `relay.jsonl`, the trace steps of each turn, as the chat page pairs them with the turns (section 8.2), the notes (section 2.3), the breaks of `audit.json`, the findings of `findings.json` and the seal state of the dashboard. A number in a file of the test that is not finite shows no value, with a problem text. The data is a JSON block with each `<`, `>` and `&` as a `\u` escape, so a text cannot end the block. The file has a `Content-Security-Policy` meta tag: `default-src 'none'`, the SHA-256 hash of each inline script and of the style, and `img-src data:; media-src data:`. Before render.js makes the nodes of a reply, export.js changes the tree: a link shows as its label and its URL as text, a button goes away, an SVG shows only as an `img`, and a source that is not a `data:` URI shows as text. An image or a video file that a Markdown link or image of a reply names, with the link grammar of render.js, goes into the file as a `data:` URI. A path in the prose of a reply adds no file. The renderer does not parse a link in code, so the file shows each file that no reply shows in a list at its end. Thus the file holds no file that it does not show. Each file uses the file rule of "Media" for the exported test folder, up to 4 MiB for each file and 32 MiB for all files ([`MAX_MEDIA` and `MAX_TOTAL`](src/nookku/export.py)). Above a limit, the file shows the path. The export reads only. It never writes into the state folder, a test folder or a seal home. It opens the output folder, checks each folder above the open folder with `..`, writes a new file in it with `dir_fd`, and renames the file to the output name, and it refuses an output name that is not a regular file. Thus a link at the output name cannot send the bytes to a record. On a system with no `dir_fd` (Windows), this check is not possible, so `nookku export` writes nothing and exits with 1.
- **Diff page.** On the dashboard, the tester selects 2 tests with the check box of each row, and the button "Compare" opens `diff.html#<old id>/<new id>`. The older test by start time is the old test. The page gets the diff from `api/diff/<old id>/<new id>` (section 7.10, "Replay") and shows the 2 tests side by side, turn by turn. At the top, it shows the counts of turns, breaks and findings of each test, as the dashboard does, and the count of changed turns. It marks each changed turn, and it shows the deleted words in the old reply and the inserted words in the new reply. The server finds each test only by the name of a test folder. An unknown test id gets 404. The diff reads only the files of the 2 test folders and changes no file. It uses the same token, `Host` and `Origin` checks and the same headers as the chat page.
- **Security.** The server listens only on `127.0.0.1`. Each path starts with `/p/<token>/` or with the session path `/p/s/` (see "Session"). The token is 32 random bytes as URL-safe base64 text. The server compares the token in constant time. It refuses a request with a wrong `Host` (403), a wrong `Origin` (403), a `POST` with no `Origin` (403), and a `POST` with a `Content-Type` that is not `application/json` (415). A wrong token gets 404. A method that is not `GET` or `POST` gets 405. Each answer has these headers, also an error answer of the HTTP server itself (a file answer has its own `Content-Security-Policy` and `X-Frame-Options`, see "Media"): the header `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob: https:; media-src 'self' data: blob: https:; frame-src 'self' data: blob: https:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Cache-Control: no-store`. The server refuses an HTTP/0.9 request, because its answer has no headers. A JSON answer gives `null` for a number that is not finite, because JSON has no `NaN` or `Infinity`. A `test` in a `POST` body with a NUL or a lone surrogate gets 400. Each connection has a timeout of 30 seconds for each read and write. The page has no inline script and loads no script or style from another site.
- **Session.** The first `GET` of the page URL `/p/<token>/` gets a `303` redirect to `/p/s/#k=<page key>` and a session cookie. After that, each request with the token gets 404, so the browser history holds no URL that works. A `POST` to the page URL gets no session. The cookie has a random name, `nookku_` and 16 hex digits, and a new value of 32 random bytes, not the token. A cookie is not for one port, so 2 page servers need 2 names. The name does not hold the port. The browser also sends the cookie to a different server on another port of the same host, for a path under `/p/s/`. Thus the cookie alone opens only the files of the page, which hold no data:
  - **Page key.** The page key is a second value of 32 random bytes. The redirect gives it only in the URL fragment, and a browser sends no fragment to a server or to a log. The script `page/key.js` runs before the other scripts of the page. It takes the key, removes the fragment from the address bar and the history with `history.replaceState`, and adds the key in the header `X-Nookku-Page` to each request of the page to its own origin. A request to `/p/s/` for a file of the page (`FILES` in `page.py`) needs the cookie. Each other request to `/p/s/` (each `api/` route, each `files/` route and the export) needs the cookie and one `X-Nookku-Page` header with the key. The server compares the cookie value and the key in constant time. A request with no cookie, a wrong cookie, no key, a wrong key or 2 key headers gets 404. A server on another port can get the cookie, but not the key: the key is only in the memory of the page origin, which includes the port.
  - **Reload and new tabs.** The page keeps the key in `sessionStorage`, so a reload of the tab works. `sessionStorage` is for one origin and one tab, and the browser removes it when the tab closes. If the browser refuses `sessionStorage`, a reload has no key. A new tab of the page, for example from "Open chat", has no key. It asks the open tabs of the page with a `BroadcastChannel`, which is also for one origin, and waits 500 ms. An open tab with the key answers. The trade-off: a process that can read the browser profile on disk can read `sessionStorage` if the browser writes it to disk, as it can read the session cookie. The page key does not protect against that process. It protects against a server on another port and against a log of a URL.
  - **Cookie.** The cookie has `Path=/p/s/`, `HttpOnly` and `SameSite=Strict`, and no `Expires`, so the browser keeps it only in memory until the browser closes. A request to `/p/s/` must have this cookie in one `Cookie` header. No reply link or media source of the page goes to a loopback host (see "Replies"). A `GET` of `/p/s/` itself with no session gets a plain text that tells the person how to get a new session, and no session. A request of data with the cookie and no correct key gets 404 with a text that tells the person to use the tab that opened the page.
  - **No new session.** The `Host` and `Origin` checks apply to each request. Each path of the page is relative, so the page works under `/p/s/`. No route makes a session, a page key or a launch code after the first launch, so a local process cannot get a session after the browser got one. If the browser closes, the person ends the test and starts a new one, or starts `nookku chat` in a separate terminal. "Open chat" in the pane of the plugin works only in the browser that has the session cookie, and only while a tab of the page with the key is open (see "Pane").
- **The page URL.** Only the person gets the URL with its token: `nookku chat` prints it to its own terminal. The URL with its token never goes into a text that the model sees, for example a hook output, a tool result, a transcript or a file that a model tool call can read. The start of the page with a test (below) keeps this rule. The harness shows the output of a `!` shell command to the model, so `nookku chat` refuses to start, prints no URL and exits with 1 if one of `CLAUDECODE`, `CODEX_THREAD_ID`, `CODEX_SANDBOX` or `CODEX_SANDBOX_NETWORK_DISABLED` is set. Claude Code sets `CLAUDECODE` in its shells. The Codex 0.162.1 binary names the 3 Codex variables for the environment of its shell commands. The server never prints the tap token.
- **Page file.** The server writes `page.json` in the state folder, with mode `0600`. It holds only `port`, `pid` and `pid_start`, and `test` for a server that a test start started, never the token or the URL. `pid_start` is the start time of the server process, with the format of `pid_start` in `current.json` (section 7.2). If the server cannot read its start time, `pid_start` is `null`. The guard denies a model tool call to this port (see "Deny addresses"). One page server runs for each project: the server holds an exclusive POSIX record lock on `page.lock` in the state folder (`fcntl.lockf`) for its whole life. A check of the lock ("Pane", and the stops of "Start with the test") reads the pid of the holder with `F_GETLK` and does not take the lock, so a check never stops a start (#454). A page server of 0.5.4 or older held a `flock` on `page.lock`. On Linux, `flock` and `lockf` are separate locks, so the server also takes the `flock`, and refuses to start if an old server holds it. On macOS, the 2 locks are one lock, so the `lockf` refuses an old server. If another process holds the lock, `nookku chat` refuses to start and exits with 1. The text names the pid only if that pid holds the lock and `page.json` names it with its `pid_start`. A `page.json` with no holder of the lock is stale, and the new server replaces it. The server removes `page.json` when it stops on Ctrl-C, `SIGTERM` or `SIGHUP`.
- **Start with the test.** If the config key `page` is not `false`, a test start (`nookku start`, the prompt `nookku start` and `nookku mode start`) starts a page server for the new test in a separate process, in a new session, with no shared standard stream (#328). A scripted test and `nookku check` start no page. This page server prints no URL to its output, so it does not use the harness shell check of `nookku chat`. It refuses to give the URL to the start in a harness shell. The rules, with the waits of [src/nookku/page_auto.py](src/nookku/page_auto.py), which are chosen values:
  - It gives the browser a launch URL `/o/<code>`, with a second random code of 32 bytes, not the page URL. The first request with the code, with a correct `Host` and `Origin`, gets the session cookie and a `303` redirect to `/p/s/#k=<page key>` (see "Session"). Then the token has no use. The code has no use after the first request. A process list can show the launch URL, and another process can make the first request before the browser. Thus a second request with the code gets status 409 and the text `nookku: another process used the launch URL of this chat page first. The chat page stopped, ...`, and the page server stops. The session stops with the server. A request with the code after `LAUNCH_WAIT` and with no first request gets 404.
  - Over SSH (`SSH_CONNECTION` or `SSH_TTY` is set), and on Linux with no `DISPLAY` and no `WAYLAND_DISPLAY`, it opens no browser. Before it opens the browser, it removes `TERM` from its environment, so that `webbrowser` does not take a text browser. It serves before it opens the browser. It waits at most 5 seconds (`OPEN_WAIT`) for the browser command. The browser is open only if a request of the launch URL comes in 10 seconds (`LAUNCH_WAIT`) from the browser command. Else each later request of the launch URL gets 404, and the browser did not open. After the first request, the page server waits 1 second (`REUSE_WAIT`) for a second request. If a second request comes before the status, the start prints `nookku: the chat page did not start: another process used the launch URL of the page first, so the page stopped. ...`. A later second request also stops the server, and the browser shows the text of the 409.
  - The start waits up to 15 seconds (`START_WAIT`) for the status of the page server. If the browser did not open, the start prints the page URL only if the stream that gets the text is a terminal and no harness shell variable is set. With `--json`, that stream is stderr. Then the page server runs. Else the start prints `The browser did not open, so the chat page did not start. To use the page, run nookku chat in a separate terminal.`, and the page server stops. The output of a hook and of a plugin command is not a terminal.
  - After an end with no evaluation (`nookku end` in a shell, `nookku mode end`, which `/nookku end` of the plugin runs, and "End test" on the page), the page server continues (#391). The page shows the end of the test, and "Export" and "Save as script" still work. The end with the evaluation (the prompt `nookku end`, and `nookku end --evaluation`) stops a page server whose `page.json` names a test that does not run, also if that test ended before. A test start also stops it before it starts the page of the new test, also if the config key `page` is `false`. The test does not run if `current.json` does not name it or its bridge does not run. The stop sends `SIGTERM` and waits 2 seconds (`STOP_WAIT`). It sends the signal only if the pid of `page.json` holds `page.lock`, `page.json` still names the pid, and the start time of the process with that pid is `pid_start` (#397). A person can write `page.json`, so the stop checks that the pid holds the lock: else the file can name another process of the user (#454). The OS can give the pid of a stopped server to a new process, and the pid of a stale `page.json` can be a new process. If a process holds `page.lock` but the start time is not `pid_start`, or `page.json` has no `pid_start` (a file of an older version), the stop sends no signal. Then the end prints a warning that names the pid and the command `kill <pid>`, and a test start starts no page and prints the same warning. Just before the signal, the stop checks the start time again. If the OS gives a pidfd (`os.pidfd_open` of Python, on Linux), the stop opens a pidfd of the process before this check and sends the signal through the pidfd. Thus a signal never goes to a new process that got the pid after the check. If the OS gives no pidfd, for example on macOS, the check and the signal are separate steps, as for the entry of a stopped bridge (section 7.2). The end never sends a signal to a process that failed the check, and the warning lets the tester stop an old server. A page server that `nookku chat` started has no `test` in `page.json`, so no end and no start stops it.
  - With no running test, the page server stops itself after 15 minutes (`IDLE_LIMIT`) with no request of the tester (#439). A request of the tester is a request that gets the session, or that passes the session and page key checks and has no header `X-Nookku-Poll`. The page sends that header only with the poll that it makes by itself each few seconds, so an open tab with no use does not keep the server on. A request that fails the checks does not count. A file of the page loads with the cookie only, and a page on another port of `127.0.0.1` can make the browser send that cookie, so such a request does not count either. A running test (`current.json` names a test whose bridge runs) counts as a request: the server checks for it each 60 seconds (`ACTIVE_CHECK`) and again before the stop. Thus the 15 minutes start at the end of the test at the latest. The idle stop does the same cleanup as `SIGTERM`. A page server that `nookku chat` started has the same idle stop, and prints `The chat page stopped after 15 minutes with no use and no test.` when it stops (#454). `nookku chat --no-idle-stop` turns the idle stop off for that server.
  - `nookku chat --stop` stops the page server of the project, also one that `nookku chat` started, and also during a test. The test continues. It sends `SIGTERM` only with the checks of the stop at the end of a test: the pid of `page.json` holds `page.lock`, `page.json` still names the pid, and the start time of the process is `pid_start`. If `page.json` is missing or names a different pid, it reads the holder pid of `page.lock` from the OS. It sends the signal to that holder only after these checks. The state folder and `page.lock` must not be symbolic links. `page.lock` must have exactly one hard link. The lock file must stay the same between the two holder checks. The holder must still hold the lock. Its start time must be known. Its command must be a `nookku chat` command of this Python. Its project root must resolve to this project root. Read its root from `--root`. If that argument is missing or relative, use the working folder of the holder from the OS. If the OS cannot give the root, send no signal. If a check fails, it sends no signal. It prints that nookku cannot confirm that pid is the chat page, gives the `kill <pid>` step and exits with 1. If a process still holds `page.lock` after the stop, it sends no further signal, prints the `kill <pid>` step and exits with 1. Only if the OS gives no holder pid, the text gives the absolute path of `page.lock` and the commands `lsof <path>` (macOS) and `fuser <path>` (Linux) that find the pid. After a successful stop, it prints `The chat page of this project (pid N) stopped.` and exits with 0. If the OS gives no pid, the stop text is `The chat page of this project stopped.` If no process holds `page.lock`, it prints `No chat page of this project runs.` and exits with 0. A page whose server stopped shows `The page server stopped.` and the commands that start a new page.
  - A page server that fails does not stop or change the test. If it does not start, or another page server of the project runs, the start prints `nookku: the chat page did not start: <reason>. The test continues.` and the test runs.
- **Pane.** In Claude Code, the plugin opens its pane when a test starts (#348). The pane shows `pane` of `nookku status --json`: the running test, else the latest test, with its state (`running`, `ended`, `stopped` or `unknown`, as on the dashboard), its count of turns in `relay.jsonl`, and the state of the chat page (`page`: `test` for a page server that a test start started, `manual` for a page server of `nookku chat`, `none` if no process holds `page.lock`). For `page`, the status reads `page.json` and reads the holder of the lock `page.lock` with `F_GETLK`. It takes no lock and changes no file. While a test runs and the pane is open, the plugin reads the status again each [5 seconds](plugins/nookku/hooks/register.tsx#L24), so a turn of the chat page shows. If the page server does not run during a test, the pane says so, and gives `nookku chat` in a separate terminal, or a new test, as the way to get a page. The pane sends no message.
  - **No secret in the pane.** The harness can show a pane or a command output to the model, and another plugin can draw a pane. Thus the pane and each text of the plugin hold no page URL, no token, no launch code, no session cookie and no page key.
  - **Open chat.** If a page server that a test start started runs for the test of the pane (`page` is `test`), the pane has the button "Open chat". This is true during the test, and after an end with no evaluation. A press runs `nookku chat --open`, which prints no URL, and the plugin shows its output. `nookku chat --open` gives the browser the session URL `http://127.0.0.1:<port>/p/s/` of the page of the running test, else of the latest test. This URL holds no token, no code and no page key. The browser opens the page only with the session cookie of the start launch, and the new tab gets the page key from an open tab of the page (see "Session"). A browser with no session gets the plain text of "Session", and no session. `nookku chat --open` makes no session, no launch code and no page server, so a local process that runs it gets no session. If no test runs, and no page of the latest test runs, it prints the step to start one. If no page server runs, it prints the step to run `nookku chat` in a separate terminal or to start a new test. If a page server of `nookku chat` runs, it prints that the URL is in the terminal of that server. If the browser does not open, it prints a step. In each of these cases, it exits with 1. The relay denies `nookku chat --open` from the model, as each `nookku chat` command.

**Blocked prompts.** A command hook alone does not keep a blocked prompt from the model API. 2 cases are measured:

- **`claude -p`.** In print mode, Claude Code can send the first prompt of a session to the model API in a request that makes the session title. The hook cannot stop this request. I tested Claude Code 2.1.296 with no preset `CLAUDE_CODE_ENTRYPOINT`. The script set `CLAUDE_AGENT_SDK_VERSION`, as an Agent SDK app does. Then the title request held the first prompt in 12 of 12 print mode runs. These runs cover both forms of the relay, with text and stream-json input. It held a later prompt in 0 of 6 runs. With no `CLAUDE_AGENT_SDK_VERSION`, print mode sent no title request in 12 of 12 runs. But a server-side flag of Claude Code controls this skip. With `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1`, 0 of 12 runs sent a title request. The interactive CLI sent none in 18 of 18 runs. The data is `cases[].summary` and `source_inspection` in [the print mode data](proofs/spikes/print-mode.json). The method is [scripts/spike_print_mode.py](scripts/spike_print_mode.py). The data does not cover a real Agent SDK app, another client of Claude Code, or a preset `CLAUDE_CODE_ENTRYPOINT`. See [#199](https://github.com/mohanraj00/nookku/issues/199) and the [upstream report](https://github.com/anthropics/claude-code/issues/100695). The relay refuses each case that the data does not show as safe (the rule **Print mode** below).
- **The Codex desktop app**, below.

The Codex desktop app can send a blocked prompt to the model API in a separate request. The relay does not cause that request. Thus a blocked main turn does not prove that the prompt reached no model. The measured versions and marker locations are in [the hook display data](proofs/spikes/hook-display.json), at `codex.desktop.version` and `codex.desktop.model_requests`. The method is [scripts/spike_hook_display.py](scripts/spike_hook_display.py), `codex --desktop`. See [#203](https://github.com/mohanraj00/nookku/issues/203). The CLI results in that data are a tested bound, not a guarantee for each version or client.

The follow-up capture records a title-description schema match, without request or response bodies. Its data is at `codex.desktop_side_requests`, with the source inspection at `codex.side_request_investigation.source_inspection`. The method is `codex --side-requests` in the same script. The schema match and the installed title generator identify chat title generation as the purpose of the measured request. In this capture, the blocked first prompt reached title generation in each new chat. The later blocked prompts appeared in no classified JSON model request. The absence claim does not cover the other HTTP requests that had no model field. The capture keeps no full bodies for those requests. This does not prove that only first prompts can reach a side request. I found no verified setting that stops it. Do not use the desktop relay when a test needs to keep each tester prompt out of every model request.

- **Relay mode.** If relay mode is on, each prompt that the tester submits goes to the tap, and the model does not receive it. If relay mode is off, the relay does nothing to prompts. If an entry is configured, `start` switches relay mode on and `end` switches it off (section 7). `on` and `off` are aliases of `start` and `end`.
- **Print mode.** The relay refuses each Claude Code session that does not run as the interactive CLI. The hook reads `CLAUDE_CODE_ENTRYPOINT`. In each run of [the print mode data](proofs/spikes/print-mode.json), the hook got `cli` in the interactive CLI and `sdk-cli` in print mode (`entrypoints_that_the_hook_saw`). Only `cli` passes. Each other value, and no value, gets the refusal, because the data does not cover it. If `CLAUDE_CODE_DISABLE_TERMINAL_TITLE` is `1`, `true`, `yes` or `on` (any case), the relay does not refuse. The relay removes only space, tab, line feed, carriage return, vertical tab and form feed around the value. Any other character gives the refusal. Else the relay blocks the prompt `nookku start`, and does not start a test. `nookku mode start` and `nookku mode on`, which the plugin command `/nookku start` runs, also refuse and exit with 1 if `CLAUDE_CODE_ENTRYPOINT` is set. I ran `claude -p "/nookku start"` 3 times in each of 2 environments, `terminal` and `agent-sdk`. Relay mode stayed off in 6 of 6 runs. With `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` (`agent-sdk-no-title`), relay mode went on in 3 of 3 runs. The data is `slash_start` in the same file. In relay mode, the relay also blocks each message that is not a control prompt. It does not send the message and writes no turn. The reason is `nookku: nothing was sent. Claude Code does not run as the interactive CLI, and then it can send a prompt to the model API in a title request. Use the interactive CLI, or set CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 in the environment that starts Claude Code. The fix: https://github.com/mohanraj00/nookku/blob/v<version>/docs/troubleshooting.md#claude-code-does-not-run-as-the-interactive-cli`. `<version>` is the version of the installed package (`print_mode.DOCS`), so the link works for an install from PyPI. `nookku end` and `nookku status` still run. The refusal cannot stop the title request of the prompt that it blocks. The Codex relay uses the rule only if `CLAUDE_CODE_ENTRYPOINT` is set. The reason: the plugin hook runs as Codex if `PLUGIN_ROOT` is set, also in Claude Code. `print_mode.applies` holds this rule.
- **Control prompts.** With an entry, a relay never relays the exact prompts `nookku start`, `nookku end` and `nookku status`, also in relay mode. It runs the command and blocks the prompt. There are 2 exceptions. If `nookku end` leaves a test to evaluate (section 9), the relay lets the prompt go to the model, with the evaluation prompt added as context. If `nookku start` has no fresh egress answer (section 7.11), the relay lets the prompt go to the model, with the discovery task added as context. The plugin also has the `/nookku` command, which never starts an evaluation.
- **Near-miss control prompt.** If relay mode is on, the relay refuses a message that is not an exact control prompt, if its first word is `nookku` in any case, or if the full message is at most `control_distance` edits from a control prompt (section 7.9). The relay folds case and joins the words with one space before it counts the edits. For example, `nookku stop`, `Nookku start`, `nookku  end` (2 spaces) and `nookk end` get the refusal, and `Is the nook table in stock?` goes to the agent. The relay does not send a refused message and writes no turn. The reason is `nookku: nothing was sent. The message is near a control prompt. The control prompts are: nookku start, nookku end, nookku status.` If relay mode is off, the hook blocks a prompt that is not an exact control prompt and is at most `control_distance` edits from a control prompt, with the same count. The first word `nookku` alone does not block the prompt, because a person can ask the model about nookku when no test runs. The reason names the nearest control prompt: `nookku: did you mean the prompt <control prompt>? Nothing was sent to the model.` If 2 control prompts have the same distance, the reason names the first in alphabetical order. For example, after the end of a test, `nooku end` gets `nookku: did you mean the prompt nookku end? Nothing was sent to the model.`, and `tell me about nookku` goes to the model. A `control_distance` of 0 turns off the rule in both modes. If the policy file is not valid, the default applies. The cases are in [`conformance/control/`](conformance/control/). In each case, `refused` is the result in relay mode, and `mode_off_hint` is the control prompt that the reason names with relay mode off, or `null` if the prompt goes to the model.
- **Lone surrogate.** If relay mode is on and the message has a lone surrogate (section 2), the relay does not send it and writes no turn. It stops the prompt from reaching the model, and it shows the tester the code point and its character number, for example "Nookku: nothing was sent. The message has a lone surrogate U+D83D at character 21." The character number counts code points from 0. The relay never changes the message.
- **Fail closed.** If relay mode is on and the relay cannot send the message, it still stops the prompt from reaching the model. It shows the error to the tester and writes the error as `shown` with `ok: false`.
- **Reply with a lone surrogate.** If the reply has a lone surrogate (section 2), the relay does not show it, because it never changes a reply. It shows "nookku: cannot read the reply: the agent reply has a lone surrogate U+D83D at character 21." and writes this text as `shown` with `ok: false`. The character number counts code points from 0. A tap that follows section 4 or section 6 refuses such a reply. Thus this occurs only with no entry, when `tap_url` names a server that does not follow section 4. If an error text of the relay has a lone surrogate, the relay shows and writes its escape text (section 2). `kit.checked` holds this rule, with an entry and with no entry.
- **No test.** With an entry, a relay sends a prompt only to a running test (section 7.2). The relay asks `bridge.current` before each prompt, so a stale `current.json` does not show as a running test. If no test runs, the relay blocks the prompt, shows "relay mode is on, but no test runs" with the step to start a test, and writes no turn. The status text of the plugin comes from `nookku status --json`, for `/nookku status`. The prompt `nookku status` gives the same text.
- **Attachments.** The relay sends only the text of a prompt, because a command hook gets only the text. In relay mode, the display layer of the plugin in Claude Code drops a prompt with an attachment, and shows `kit.ATTACHMENTS_REASON` from `nookku status --json`. If that command fails, it drops the prompt and shows the error. In Claude Code 2.1.295, the plugin dropped a prompt with an image, and the relay record got only the next text prompt ([data](proofs/plugin/load.json), [method](scripts/proof_plugin_load.py)). With the project hooks, or in Codex, the relay sends the text of a prompt with an attachment, and the agent does not get the attachment.
- **Display.** The relay blocks each relayed prompt, and the `reason` of the block is the text to show: the reply byte for byte, or the error. Claude Code and Codex show this reason to the person and do not give it to the model ([#176, #193](proofs/spikes/hook-display.json)). `codex exec` shows no reason. The relay also writes the relay record, and `nookku view` prints each turn from it. The pane of the plugin in Claude Code shows the last [40 lines](plugins/nookku/hooks/register.tsx#L21) of `nookku view --no-follow`, under the state of the test (see "Pane").
- **Project root.** `nookku hook` takes the project from `--root`. With no `--root`, it takes `CLAUDE_PROJECT_DIR` (only in Claude Code), else the `cwd` of the event, else its working folder. A Codex hook can inherit `CLAUDE_PROJECT_DIR` from a Claude Code session of another project. A plugin hook does not know the project when it is installed, so it gives no `--root`. The plugin runs its hooks in each project, so a project with no `.nookku/` folder gets no answer from the hook, except the deny of the policy file. If the `nookku` command is not on `PATH`, the shell guard of the plugin (`plugins/nookku/hooks/nookku-hook.sh`) blocks the prompt and denies the tool call when the mode file does not say `off` or `current.json` exists.
- **Hook time.** `nookku hook` imports only the modules that its rule needs. [`tests/test_hook_imports.py`](tests/test_hook_imports.py) fails if a hook event imports more. The time of a warm event is in [`proofs/hook-time/hook-latency.json`](proofs/hook-time/hook-latency.json). The method is [`scripts/spike_hook_latency.py`](scripts/spike_hook_latency.py).
- **Streams.** If the tap response is a stream (section 4.1), the relay reads the complete body and joins the reply with the rules of the adapter. It shows the reply only when the stream is complete. It does not show the parts. If the stream failed, the relay shows the error and writes it as `shown` with `ok: false`.
- **Stream request.** For an agent that runs as an HTTP server, the `openai` adapter of a relay sends `"stream": false` in each request. If the option `openai_stream` is `true`, it sends `"stream": true`, for an agent that streams only on request. The default is `false`. The relay reads it as the key `openai_stream` in `.nookku/config.json`, a boolean. A test with an entry uses the agent contract (section 6), so this option does not apply.
- **Transcript.** `nookku transcript` prints the turns of the relay record for the model. Its first line gives the scope and the number of turns. Its second line is this legend: "Legend: ok (an agent block): the agent answered and the relay showed its reply. It does not judge the reply. Not ok (a relay error block): the relay got no reply and shows its own error text." Each turn has a tester block with `said`. Then it has an agent block with `shown`, or a relay error block with `shown` if `ok` is `false`. The turns show no hashes and no session ids. With an entry, the scope is each session of the tester test (section 9.1), or of `--test <test-id>`. If there is no tester test, the scope is the latest test. With no entry, the scope is the session of the last turn, or `--session <id>`. The `transcript` tool of `nookku mcp` (below) gives this text in pages, so both forms give the model the same text. With `trace: true`, the tool gives the text of `nookku transcript --trace` (section 9.2).
- **MCP server.** `nookku mcp` is an MCP server over stdio with the read-only tools `transcript` and `status`. Its project is `--root`, else its working folder. It does not read `CLAUDE_PROJECT_DIR`, because a Codex can inherit it from a Claude Code session of another project. Claude Code and Codex start the server of the plugin in the project ([data](proofs/plugin/load.json)). The `transcript` tool gives the text of `nookku transcript` (with `trace`, `test`, `all` and `compact` as in the CLI) in pages:
  - A page ends at a line end if it can. With its footer, it holds at most `page_tokens` (default 2000) of the estimate `nookku.mcp.estimate_tokens`: 1/4 for each ASCII letter, digit or space, 1/2 for each other ASCII character, 1 for each other BMP character and 2 for each other character.
  - Each page ends with a footer: the page number, the page count, the character offsets in the whole text, the SHA-256 of the page text, and the next page. A page with no footer was cut by the harness.
  - The joined pages, without their footers, are the text of `nookku transcript`, character for character.
  - A tool result has text content only. With `structuredContent`, Codex 0.162.0 gave the model only that JSON and not the text ([data](proofs/spikes/codex-display.json), [method](scripts/spike_codex_display.py)).
  - A page of the default bound got to the model unchanged in Claude Code 2.1.295 and Codex 0.162.0, for English, text that is not English, JSON and emoji. Codex changed each page of 12313 bytes or more. Claude Code kept each page up to 30015 bytes. Data: [`proofs/mcp/transcript-pages.json`](proofs/mcp/transcript-pages.json). Method: [`scripts/measure_transcript_pages.py`](scripts/measure_transcript_pages.py).
- **Deny.** The relay denies a model tool call if its input contains the host and port of the tap, the agent or the chat page, as `<host>:<port>` or as the shell socket path `/dev/tcp/<host>/<port>` or `/dev/udp/<host>/<port>`. A port can have leading zeros, and a port followed by more digits does not match. File tools (read, write, edit, search) are not denied, because a file that names an address does not call it. Every other tool is denied, including tools that the relay does not know. The deny is best effort. The audit finds each message that goes through the tap. A call to the agent around the tap is in neither record.
- **Deny addresses.** The deny uses `tap_url` and `agent_url` of `config.json`. During a test, it also uses `tap_url` of `current.json`. If `page.json` exists, it also uses `127.0.0.1:<port>` of the chat page, with a test and with no test. If `config.json` breaks the rule of the one reader (section 7.1), the relay keeps each of `tap_url`, `agent_url`, `record` and `entry` that has the right type. If `config.json` exists but is not valid JSON or not a JSON object, the relay uses the default values of these keys. Thus a broken file never gives fewer denies than a file with the default values. If the project has no `config.json`, the deny uses only `tap_url` of `current.json` and the port of `page.json`.
- **Guard fields.** For a tool that is not a shell or a file tool, for example an MCP tool, each deny of this section reads only the fields of the policy key `guard_fields` (section 7.9), at each depth of the input. The other fields are free text, for example the body of a document. The shell tools, `write_stdin` and the file tools keep their rules, because each field of their input can be a command or a path. In a project with no state folder, the default `guard_fields` apply to the deny of the policy file. If the policy file is not valid, each field counts, so a broken file does not weaken the guard. The `blocked_call` row keeps the whole input. The conformance cases are in [`conformance/guard/`](conformance/guard/), with the names that start with `other_tool`.
- **Test files.** The relay checks the paths that a model tool call can write, not the text of the call. The conformance cases are in [`conformance/guard/`](conformance/guard/).
  - A file write tool writes its targets: `file_path`, `notebook_path` or `path`, and the file names in the patch headers of an `apply_patch` call. The relay also resolves a target from the `cwd` of the event, and follows each symbolic link. The content of a file names no target.
  - A shell command writes each output redirect target, and each word of each part that does not pass the read check. If a part does not pass it, each variable assignment of the command is a target too, because a variable can carry a path to a program. A target word can be code, for example the argument of `python3 -c`, so the relay also splits it at spaces, quotes, brackets, commas and shell operators, and checks each part. Before the check, the relay removes the body of each here-document whose program only stores or shows it: `cat`, `tee`, `gh`, `jq`, `wc`, `grep`, `head`, `tail`, `sort`, `git commit`, `git tag` and `git notes`. For each other program, for example `python -`, the body is code, so it stays. The output of such a program can go to a program that runs it. Thus the here-document is data only if the relay can parse its line, and the line has no pipe, no bracket and no `\` at its end. The body of `cat <<'EOF' | bash` is code. The shell runs each command substitution, `$(` or a backquote, in the body of a here-document whose end word has no quote. Thus a body of data with a command substitution stays too, for example `$(cat keys/stock.json)` below `cat <<EOF`. The relay knows the start of a here-document in this form: `<<`, an optional `-`, and an end word of letters, digits and `_`, with or without one pair of quotes around the word. The body of a here-document with another start stays. If the check cannot parse the command, each word that names the state folder is a target.
  - Each other tool writes each word of its input.
  - A word names a path in a state folder if one of its parts is `.nookku`. The match ignores case, comes after the relay removes each `..`, and takes a glob part that starts with a dot as the shell does. The part after `=`, as in `of=<path>`, is a path too.
  - If the tests folder is outside the state folder (section 7), a path in it counts as the same path in `.nookku/tests/`. The relay protects 3 kinds of such folders: the tests folder of its own `NOOKKU_TESTS_DIR`, each folder of `.nookku/tests-dirs.json` (section 7), and the folder that holds the folder of the running test (`dir` of `current.json`). The relay gets no `--tests-dir` option, so the second and the third kind cover a test that a command started with the option, also after the test ends. A word names a path in such a folder if, after the relay removes each `..`, its parts start with the parts of the folder. A relative word starts at the `cwd` of the call, and `~` is the home folder. In a shell command, a relative word also starts at each folder that the command changes to: the word after `cd` or `pushd`, and the value of `-C` or `--directory`, also in the code of `bash -c` or in brackets. A relative folder starts at the folder before it, or at the `cwd`. The relay also uses the real path of each such folder and the home folder, because `cd` with no folder goes there. If the command changes to a folder that the relay cannot know (`cd -`, or a word with `$`, `%` or `~user`), each folder above a protected tests folder counts too. Thus `cd /vol && rm tests/t1/tap.jsonl` names `/vol/tests/t1/tap.jsonl` (#507). The relay does not deny a write to a folder above a protected folder, for example `rm -r /vol`, because a common command such as `git add .` in the project also names a folder above `.nookku/`. The seal and `nookku verify` show such a change (section 7.4). The match ignores case and takes each glob part as the shell does. The relay compares the word with the absolute path of the folder and with its real path. A word that names `NOOKKU_TESTS_DIR` (`$NOOKKU_TESTS_DIR`, `${NOOKKU_TESTS_DIR}` or `%NOOKKU_TESTS_DIR%`) names `.nookku/tests`. The conformance cases are in [`conformance/guard/`](conformance/guard/), with the names that contain `tests_dir`.

  During a test, the relay denies each tool call, except a read with a file tool, that names a path in `.nookku/` or in a tests folder of the rule above. For a shell command, a read also counts, but the body of a here-document that is data does not. The relay also denies a shell command with a `cwd` in the state folder or in such a tests folder. The reason is `nookku: a test runs, so a tool call may not name <name> until the test ends. The file tools may read it.`

  When no test runs, a tool call can change `config.json` and the files of the entry. The relay denies a write to a record or a state file of nookku:
  - the state folder itself;
  - `tests/`, except `report.md` in a test folder. A folder name with a glob character, or a sealed refusal record (section 7.8), gets no such exception;
  - `scripts/`, the saved scripts (section 7.10);
  - `gates/`, the gate results (section 7.15);
  - `differentials/`, the results of the differential runs (section 7.19);
  - `releases/`, the release records (section 7.20);
  - `plans/` and `attempts.jsonl`, the fixed plans and the log of the attempts of gate runs (section 7.21);
  - `persona-runs/`, the persona reports (section 7.24);
  - `current.json`, `mode`, `relay.jsonl`, `tap.jsonl`, `ending.json`, `page.json`, `page.lock`, `send.lock`, `tests-dirs.json`, `refusals.jsonl` (section 7.8) and `runs/`;
  - `seals/`, the seal copies in the nookku home.

  It also denies a shell command that does not pass the read check and changes to the state folder or to a tests folder of the rule above with `cd`, or has a `cwd` or a Codex `workdir` in it. The reason is `nookku: <name> is a record or a state file of nookku. Only nookku writes it. A command may read it.` `<name>` is the path as the call gives it. For a shell command, one more sentence gives the cause:
  - `"<program>" is not a read command.` for a program that is not a read program, for example `"rm"` or `"$X"`;
  - `"<program>" with these arguments can write.` for a read program whose arguments fail the read check, for example `sed -i` or `command rm`;
  - `The redirect "<operator>" writes it.` for an output redirect;
  - `The read check does not accept the assignment "<word>".` for a variable assignment that the read check refuses, for example `PATH=/tmp`;
  - `The guard cannot parse the command.` if the check cannot parse the command, for example a command with `$(...)`.

  The relay writes the `blocked_call` row of a deny after a test to `denied.jsonl` in the folder of the tester test (section 9.1), or of the latest test if there is no tester test, so that the sealed `relay.jsonl` does not change (section 7.4).
- **Policy file.** The relay denies each model tool call that can change `.nookku/policy.json` (section 7.9), with a test and with no test. It applies this deny before each other deny. The reason is `nookku: only a person changes .nookku/policy.json, with nookku policy set in a shell.` The relay denies:
  - a call, except a file tool, that does not pass the read check and whose input names `policy.json` and `.nookku`. For a shell command, the body of a here-document that is data does not count (see "Test files");
  - a write tool call with a target (see "Test files") that is the policy file, also after the relay resolves it from the `cwd` of the event and follows each symbolic link;
  - a call that does not pass the read check and names `nookku policy`, for example `nookku policy set`;
  - a call that does not pass the read check, names `policy.json`, and has a `cwd` in `.nookku/`;
  - a call of a tool that is not a shell or a file tool, for example `write_stdin` of a persistent Codex shell, that names `policy.json`. Its input does not show the folder where its text runs.

  Each match ignores case, because the file system of macOS and Windows ignores case. If the project has no `.nookku/` folder, the relay applies only this deny and writes no record, so that the model cannot write a weak policy before the first test. Like each deny, it is best effort: a command can change the file with a name that the relay does not see. The manifest records the policy of each test.
- **Entry.** During a test, the relay denies a model tool call, except file tools, that names the entry and does not pass the read check. The names of the entry are the base name of each entry argument with the file type `.py`, `.js`, `.mjs`, `.cjs`, `.ts`, `.sh` or `.rb`, and the argument after `-m`. The relay looks for each name in the input, and in each word of a shell command after it removes the quotes and escapes. A word with `*`, `?` or `[` matches a name as a glob. An entry with no such argument, for example `npm run agent`, has no names.
- **Drive commands.** Only a person starts, ends or drives a test. The relay denies a model shell command, or the text of `write_stdin`, that runs `nookku start`, `nookku end`, `nookku hook`, `nookku run`, `nookku chat` (also with its old name `page`), `nookku script`, `nookku replay`, `nookku gate` (except `nookku gate verify` and `nookku gate release verify`), `nookku differential` (except `nookku differential verify`), `nookku persona` (except `nookku persona verify`), `nookku adjudicate`, `nookku evaluation`, `nookku mode` with `on`, `off`, `start` or `end`, or `nookku init --remove`, also with a short form of the flag such as `--rem`. `init --remove` removes the project hooks, so the next message would go to the model. `nookku chat` prints the page URL with its token, so a model that runs it could send messages as the tester. `nookku script save` writes a saved script (section 7.10), so a model that runs it could change the messages of the next scripted test. `nookku replay` runs a scripted test, so the relay denies it with each policy, also with the policy key `scripts` set to `model`. `nookku gate` runs a set of scripted tests (section 7.15), so the relay denies it the same way. Only `gate verify` as the first word after `gate` passes, and `gate release verify` with no flag between its words (section 7.20). `nookku differential` runs 2 scripted tests (section 7.19), so the relay denies it the same way. Only `differential verify` as the first word after `differential` passes. `nookku persona` runs a group of tests with a simulated user (section 7.24), so the relay denies it the same way. Only `verify` as the first word after `persona` passes. `nookku adjudicate` writes the decision of a person about an answer key mismatch (section 7.17), and it can change a verdict from `fail` to `pass`, so the relay denies it with each policy. `nookku evaluation` writes the issue rows of an evaluation and sets their author type (section 9.4), so the relay denies it the same way. The shell can change a word before `nookku` gets it, for example in `C=adjudicate; nookku "$C"`. A word is an expanded word if it has `$`, a backquote, `*`, `?`, `[` or `{`. The relay cannot know the subcommand of an expanded word, so it denies a `nookku` command, also as `python -m nookku`, if the first word that is not an option is an expanded word, if a word after `mode` is an expanded word, or if an argument of `init` is an expanded word. The deny reason is `nookku: the shell expands a word of this nookku command, so the relay cannot know its subcommand. Only a person drives a test. Write each word of the command as plain text.` An expanded word after a subcommand that is a plain word and not `mode` or `init` passes, for example `nookku audit "$TEST"`. In the text of a command that the relay cannot parse, a word with a quote or a backslash is also an expanded word. The relay knows a `nookku` command only by its program name as a plain word. It does not know a program name that comes from a variable, as SECURITY.md says: the deny is best effort. It also denies a command that imports the package: `import nookku`, `from nookku`, `import_module("nookku...")`, `__import__("nookku...")` or `python -m nookku.<module>`. The deny applies with a test, with no test, and in a project with no state folder.
  - The relay finds the program after variable assignments, after the launchers `env`, `exec`, `nohup`, `time`, `command`, `sudo`, `uvx`, `uv run` and `pipx run`, in `python -m nookku`, and in the code of `sh -c` or `bash -lc`. If the check cannot parse the command, the relay reads its text. A command that passes the read check does not import the package, for example `grep "import nookku"`. The body of a here-document that is data does not count.
  - A launcher option can take a value, for example `uv run --python python3 nookku start`. After a launcher, the relay reads each later word that runs `nookku`, `python` or a shell. The `env` option `-S` or `--split-string` holds a command, for example `env -S 'nookku start'`, so the relay reads the text from that option. The text of a variable value, for example `env NOTE='nookku start' echo ok`, does not drive a test.
  - The module of `python -m` can be attached, as in `-mnookku`, or follow a group of flags, as in `-Im nookku`. The value of `-W`, `-X` or `--check-hash-based-pycs` is not the script. The code of `sh -c` can follow `--`.
  - If a shell or `python` reads its standard input, for example `echo 'nookku start' | bash`, the relay reads the text of the full command. A shell reads its standard input if it has no `-c` and has `-s` or no script. `python` reads it if it has no script, or the script `-`.
  - `nookku run` passes if the policy key `scripts` is `model` (section 7.9). The relay reads each part of the command, so `nookku run --script refunds.jsonl; nookku start` gets the deny. `nookku check`, `nookku mode`, `nookku mode status` and the read commands pass.
  - The reason is `nookku: only a person runs <command>. A model command may not drive a test. To run a scenario, use nookku run --script, if the policy key scripts is model.` For an import, it is `nookku: a model command may not import nookku, because a script can drive a test with it. To run a scenario, use nookku run --script, if the policy key scripts is model.`
  - The deny is best effort. A model can still write a script that does not name the package, for example a script that sends HTTP requests to the tap. The conformance cases are in [`conformance/guard/`](conformance/guard/).
- **Answer keys.** The policy key `answer_keys` (section 7.9) names the answer keys of the project: files, or folders with each file in them. A key that the harness model can read does not test the app that this model builds. The relay denies a model tool call that names an answer key, for a read and for a write, with a test and with no test. The test itself reads the key, because the bridge is not a tool call (section 7.17).
  - A word names a key if its path is the path of a key or a path in it. The relay removes each `..`. A relative word starts at the `cwd` of the call, and `~` is the home folder. The match ignores case, and a glob part matches as the shell would. A bracket expression with a class, for example `[[:alpha:]]`, matches each character, and `[^a]` is `[!a]`. A part `**` matches 0 or more folders. If a `**` matches the last part of a key and more parts come after it, the word names the key only if a file or a folder in the key has such a path, for example `**/*.json` for the key folder `keys` with the file `keys/2026/stock.json`. The relay reads at most 10000 names in a key folder for this. After that, the word names the key. The limit of 10000 is a chosen value. The part after `=`, `:` or `@` of a word like `if=PATH`, `HEAD:PATH` or `@PATH` is a path too. A path that reaches a key through a symlink that exists names the key. For a word with a glob, the relay resolves the symlinks of the parts before the first part with a glob.
  - A file tool gives its target path (`file_path`, `notebook_path` or `path`), the file names of a patch, and the glob of a search (`pattern` or `glob`), which starts at the path of the search. A search tool reads a glob as a line of `.gitignore`, so the relay does the same. It expands each brace group: `*.{json,md}` gives `*.json` and `*.md`. A glob with no `/` before its last part matches in each folder below the path of the search, as `**/` before it would. A `/` at the start of a glob means the path of the search. The content of a write names no key.
  - A shell command gives each of its words, split at white space, quotes, brackets, commas and shell operators. Thus a path in code, for example in `python3 -c`, names the key. The body of each here-document counts too, also a body that is data, because a command can run the body or store it as a script. A command also gives each word of the shell without its quotes and backslashes, for example `keys/stock.json` for `keys/"stock.json"` and for `keys/sto\ck.json`, and each word that a brace expansion gives, for example `keys/stock.json` for `keys/{stock.json,list.json}`. A word or a glob that gives more than 64 words names a key. The limit of 64 is a chosen value. A group in brackets can be a part of a glob, for example `keys/(stock).json` or `keys/@(stock|list).json`. Thus a command also gives each word with `*` for each such group, to 8 levels of groups. The limit of 8 is a chosen value. For this word, `<name>` of the reason is the word with the `*`. The value of the option `-g`, `--glob`, `--iglob`, `--include`, `-name` or `-iname` is the glob of a search, with the rules of a file tool. The value of the option `-path`, `-ipath`, `-wholename` or `-iwholename` is a glob of the whole path, and its `*` also matches `/`. Thus this glob names a key if it matches the key from a folder at each depth. The command does not show the path of the search. Thus the glob starts at each folder of a relative word, and at each word of the command that is not an option. A relative word also starts at each folder that the command changes to. If the command changes to a folder that the relay cannot know, each folder above a key counts. The shell can expand a word with `$` to any path. Thus such a word names a key if consecutive parts of its path are the path of the key in the project, for example `$SHOP/keys/stock.json`.
  - Another tool gives the words of its fields of `guard_fields` (section 7.9), with the rules of a shell command, because a field can hold a command. For the input of a persistent shell (`write_stdin`), each folder above a key counts too, because the input does not show its folder.
  - The reason is `nookku: <name> names an answer key of the policy key answer_keys. A model tool call may not read it or change it. Only a person and a test read it.` `<name>` is the word as the call gives it. The relay writes a `blocked_call` row (section 2.2), as for each deny.
  - If the policy file is not valid because of another key, the relay still uses a valid `answer_keys` value.
  - The deny is best effort. A word that names only a folder above a key does not name the key, so a search of that folder, for example `grep -r` in the project root, can show lines of the key. A program that the model starts can build the path in a way that the relay cannot see, for example from 2 parts, or it can run a script that the model wrote before. The entry is not a tool call, so this rule does not stop a read by the entry (section 7.17). The cases of [`conformance/guard/`](conformance/guard/) with a name that starts with `key_` or `test_key_` give the denies and the calls that pass. Claude Code 2.1.319 got the deny for a `Read` call and for a `cat` command, with the project hooks ([data](proofs/key-guard/hooks-claude-code.json)) and with the plugin ([data](proofs/key-guard/plugin-claude-code.json), [method](scripts/proof_key_guard.py)).
- **Read check.** A tool call passes the read check only if it is a shell tool call (`Bash`, `shell`, `local_shell` or `exec_command`) and its command obeys these rules. Each other tool call fails, so the deny fails closed.
  - The relay removes the body of each here-document, then splits the command at `;`, `&`, `|` and new lines. A body with a command substitution that the shell runs stays (see "Test files"), so such a command does not pass.
  - Each part starts with a read program, or has only variable assignments. An assignment to `PATH`, `IFS`, `CDPATH`, `ENV`, `BASH_ENV`, `SHELLOPTS`, `BASHOPTS`, `PS4`, `PROMPT_COMMAND`, or a variable that starts with `LD_` or `DYLD_`, fails. The read programs are `cat`, `head`, `tail`, `grep`, `egrep`, `fgrep`, `rg`, `jq`, `wc`, `ls`, `nl`, `cut`, `sort`, `diff`, `cmp`, `stat`, `sha256sum`, `shasum`, `echo`, `printf`, `pwd`, `cd`, `sed`, `find`, `which`, `type`, `command` or `nookku`, and each program of the policy key `guard_reads` (section 7.9) that is not in this list. The deny of the policy file does not use `guard_reads`, because a program that a person adds can write. A variable can be an argument, for example `cat $T/relay.jsonl` or `cat ${T}/relay.jsonl`, but not the program.
  - `sed` needs `-n`, and each of its scripts, without its `/regex/` addresses, has only line addresses and the commands `p`, `P`, `=`, `q`, `Q`, `d` and `n`. An option that the check does not know fails, for example `-i` or `-f`. `sort` has no `-o`. `rg` has no `--pre`. `find` has no `-delete`, `-exec`, `-execdir`, `-ok`, `-okdir`, `-fls`, `-fprint`, `-fprint0` or `-fprintf`. `nookku` runs `transcript`, `audit`, `status` or `view`. `command` needs `-v` or `-V` as its first argument, because without it `command` runs its argument as a program.
  - Each output redirect writes `/dev/null` or a file with the name `report.md`, or it copies a file descriptor.
  - The command has no `(`, `)`, `$(` or backquote, and each quote ends.
- **Deny fails closed.** If `NOOKKU_TESTS_DIR` breaks the rule of section 7 and the folder `.nookku/` exists, the relay denies each tool call and blocks each control prompt with the error, so that no test file is left with no deny. If `.nookku/tests-dirs.json` exists but breaks its rule (section 7), the relay denies each tool call with the error. The relay applies the denies that need only the state folder before it reads the config. These are the deny of test files, the deny of the entry of the running test (from its `manifest.json`), and the deny of the tap of the running test. Thus a config that does not load does not stop them. If the relay fails on a tool call and the folder `.nookku/` exists, it denies the tool call, also when relay mode is off. Without this folder, only the deny of the policy file applies.
- The deny of test files and of the entry is best effort, like the deny of the tap. A model can change a file or run the app with a command that does not name it.
- **History.** For the `openai` adapter, the relay sends the turns of the current session that have `ok: true`, then the new message. In a test, the relay sends the turns of the test that have `ok: true` as `history`. If a line of the relay record is not valid (section 2), the relay stops with that error and sends nothing to the tap.

## 6. Agent contract, version 1

The agent contract defines what goes into the agent and what comes out of it. In stdio mode, the entry speaks it on stdin and stdout.

- Each message is one UTF-8 JSON object on one line, with one `\n` at the end. A line has no other `\n` or `\r` bytes. JSON escapes these characters in strings.
- Stdout is only for contract lines. The agent writes its logs to stderr.
- The agent reads one input line, then writes one output line. It does not write a line without an input.
- In a scripted test with a second message (section 7.10), the tap writes an input line before the output line of the input line before it (section 4.2). An agent that reads one line at a time gets the second message after its reply, as a queue. An agent can also read its stdin during a turn. Then it can refuse the second message, stop the first turn or do both turns. It writes 1 output line for each input line, with the `id` of that line, in any order. The `history` of a second message does not have the turn that is not complete.
- The agent exits when its stdin closes.

Input:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `id` | string | A new id for each message. The output must have the same id. |
| `session` | string | The conversation. In a test, it is the test id. |
| `message` | string | The exact text that the tester typed. |
| `history` | list | The earlier turns of the conversation, as `{"message": string, "reply": string}` objects, oldest first. The agent can use it or keep its own state. |

**Structured input.** An entry can declare that it accepts structured input with the config key `structured_entries`. The list has `null` for the default entry, or names from `entries` for named entries. A script with structured input refuses to start if its selected entry is not in the list.

A structured input is a JSON object with exactly `kind`, `name` and `value`. The kind is `form` or `action`. The name is a string that is not empty. The value can be any JSON value. All strings must hold Unicode scalar values. The canonical input text is the JSON object with keys sorted in Unicode code point order, including keys of objects inside `value`. It has no white space between fields and items. It uses the JSON escapes for quotes, backslashes and control characters, with other Unicode characters as themselves. The number representation is that of the Python JSON encoder for an integer or a finite float. Non-finite numbers and duplicate keys are invalid.

The input line has `v: 2` when the current input or an input in `history` is structured. The fields `id`, `session` and `history` stay as before. In place of `message`, a structured turn has `input`, holding the input object. Each history object of a structured turn has the same `input` object and its `reply`. A text turn and a text history object keep `message`. Each turn has exactly one of `message` and `input`. The output format stays at version 1. An entry that does not declare structured input gets only version 1 request lines. The entry must use the value of `input` directly as a form answer or action.

Output: an object with `v: 1`, the same `id`, and exactly one of these fields:

| Field | Type | Meaning |
|---|---|---|
| `reply` | string | The exact text of the agent's reply. |
| `error` | string | Why the agent has no reply. |

Other fields are allowed and ignored.

An output line is not valid in these cases. The tap returns status 502 for it and writes an `unparsed` row (section 4.2).

- The line has both `reply` and `error`, also if one of them is `null`.
- The line has neither `reply` nor `error`, or the field is not a string.
- The line contains `NaN`, `Infinity` or `-Infinity`. These are not JSON values. This rule applies to an input line too.

In stdio mode, a line with no `id` or with a different `id` is a stray line, not an output line (section 4.2). This rule applies to stdio mode only. An HTTP response has one body, and that body is the output line. If the body has no `id` or a different `id`, it is not valid.

The tap and the relay read an output line with these same rules.

The Python helper `nookku.agent.serve(reply)` speaks this contract for a function `reply(message, history) -> str`. It writes its contract lines to the original stdout, and it sends all other output of the process to stderr.

### 6.1 Environment of the entry

In a test, the bridge gives the entry 2 variables, together with the variables of section 7:

| Variable | Value |
|---|---|
| `NOOKKU_TEST_DIR` | The absolute path of the test folder. |
| `NOOKKU_TEST_ID` | The test id. It is also the `session` of each input line. |

An app can keep its state for the test in the subfolder `app-state/` of the test folder, for example an event log. The seal covers each file of the test folder (section 7.4), so `verify` shows a change to these files after the end of the test. The evaluation reads `app-state/` if it exists. Only the app writes there: the relay denies a model write to the test folder (section 5). A child process of the app, for example its model harness, can inherit `NOOKKU_TEST_DIR`, so during a test the relay also denies a tool call that names the variable. A backend may not use one of these 2 variables as its `env`.

`NOOKKU_TEST_DIR` is not `NOOKKU_TESTS_DIR`. `NOOKKU_TEST_DIR` is the folder of one test, and only the bridge sets it, for the entry. `NOOKKU_TESTS_DIR` is the folder that holds the folders of all tests (section 7), and the tester sets it.

In untrusted entry mode (section 7.15), the bridge supplies these variables and those of its receivers and proxies, and any test credentials that it selects. `HOME`, `TMPDIR` and `NOOKKU_TEST_DIR` name the scratch folder. The config key `entry_env` is a list of variable names to copy from the gate environment. A name with no value set causes a refusal before any test. The normal mode ignores this key. In untrusted entry mode, the entry gets no `PATH` unless `entry_env` names it. For a command with no slash, the runner searches the supplied `PATH` or the operating system default search path. A command with a slash uses that path.

## 7. Tests

A test runs the entry from `start` to `end`. A new conversation is a new test: each test starts a new entry process with a new test id.

**The state folder.** `.nookku/` in the project holds the configuration and the tests. verbatim-relay 0.3.x and earlier used `.verbatim-relay/`. Each command with a project root moves `.verbatim-relay/` to `.nookku/` before it does its work, with one rename, so each record and each seal stays as it is. `nookku gate run --entry-account` moves the folder after it checks the platform and the account, and before it starts a test. If it cannot move the folder, it exits with 2. A `record` path in `.verbatim-relay/` in `config.json` then changes to the same file in `.nookku/`. If both folders exist, nothing moves: the command stops with exit 1, and the relay blocks the event with exit 2.

**The tests folder.** The tests folder holds one folder for each test (section 7.2). Each command that reads or writes a test finds the tests folder with this order:

1. The option `--tests-dir PATH` of the command. A relative path starts at the current folder. The command keeps the absolute path in `NOOKKU_TESTS_DIR`, so each child process, for example the bridge and the chat page server, uses the same folder.
2. The environment variable `NOOKKU_TESTS_DIR`. An empty value counts as no value.
3. `.nookku/tests/` in the project.

Thus a mounted volume can keep the tests when the project folder is removed, for example when a pod stops. The value of the variable must be an absolute path. It must not be in a state folder (a part `.nookku`, in any case), except `.nookku/tests` of the project itself. It must not be the project root or a folder above it, because then each folder of the project looks like a test. If the value breaks a rule, the command stops with exit 1 and the error, and does not read or write a test. A folder in the tests folder is a test folder only if its name is a test id: an ASCII letter or digit, then ASCII letters, digits, `_` and `-`. Thus a folder such as `lost+found` of a volume is not a test. The relay in the harness gets no option. It reads `NOOKKU_TESTS_DIR` of the harness and the file `.nookku/tests-dirs.json` (section 5). At the start of each test in a tests folder that is not `.nookku/tests`, the start adds the absolute path of the folder to this file, as its last folder. The file is `{"v": 1, "folders": [<absolute path>, ...]}`, with the newest folder last and each folder one time. Thus the last folder is the tests folder of the last such test. The list only becomes longer, so a later test in another folder, for example a `nookku run` of the model, does not remove the protection of a folder before it. Only nookku writes the file: the relay denies a model write to it (section 5). Nookku writes a new file and then replaces the old one, so a link in the state folder does not get the text. If the file exists but is not valid JSON, has another form, or has a folder that is not an absolute path, the relay denies each tool call, and no test starts. A person can remove the file. Then the relay protects only the folder of its `NOOKKU_TESTS_DIR` and of a running test. If the start cannot write the file, no test starts. The state files (`current.json`, `mode`, `send.lock`, `tests-dirs.json` and the others of section 5) stay in `.nookku/`. The seal of a test is in its test folder, and its copy stays in the nookku home (section 7.4). The conformance cases of the guard are in [`conformance/guard/`](conformance/guard/), with the names that contain `tests_dir`.

### 7.1 Configuration

`.nookku/config.json` holds the test configuration:

| Key | Type | Meaning |
|---|---|---|
| `entry` | list of strings | The entry command, as an argument vector. It runs in the project root. |
| `models` | list of strings | The harnesses that the app uses for its model sessions: `claude-code`, `codex`, both or none. |
| `evaluate` | boolean | Optional. `false` stops the evaluation at the end of a test (section 9). The default is `true`. |
| `otel` | boolean | Optional. `false` stops the OTLP receiver of a test (section 7.5). The default is `true`. |
| `entries` | object | Optional. Named entry argument vectors for a scripted test ([section 7.10](#710-scripted-tests)) or a verifier ([section 11](#11-verifier-measurement)). A name has letters, digits, `_`, `.` and `-`, and starts with a letter or a digit. `entry` stays the default entry for a test. |
| `structured_entries` | list | Optional. A list of `null` for the default entry or names from `entries` that accept structured input (section 6). The default is empty. |
| `check_message` | string | Optional. The one message of `nookku check`. It must have a character that is not white space, and no lone surrogate. The default is `Hello from nookku check. What can you help me with?`. |
| `repeated_reply` | integer | Optional. The count of consecutive turns with the same reply that gives a `repeated_reply` finding (section 8.6). It must be 0 or 2 or more. `0` turns the check off. The default is 2. |
| `model_reply_field` | string | Optional. The dot path of the client text in the JSON of a structured model output, for the `reply_not_from_model` check (section 8.6). Each part of the path has at least 1 character. The default is empty: the check uses the full text of each model output. |
| `model_reply_match` | string | Optional. `exact`, `normalized` or `off`: the match of the `reply_not_from_model` check (section 8.6). The default is `normalized`. |
| `citation_field` | string | Optional. The dot path of the source locators in the JSON of a reply, for the `citation_not_read` and `citation_missing` checks (section 8.6). Each part of the path has at least 1 character. The default is empty: the checks do not run. |
| `citation_prefix` | string | Optional. A text that the `citation_not_read` and `citation_out_of_scope` checks remove from the start of a locator before the match (section 8.6). The default is empty. |
| `citation_scope` | list of strings | Optional. The citation scope of the test: the source locators that a reply can cite, for the `citation_out_of_scope` check (section 8.6). A string that ends with `*` is a prefix: a locator that starts with the string before the `*` is in the scope. Each other string is one locator. Each string has a character that is not white space and no lone surrogate. Else the error is `.nookku/config.json: 'citation_scope' must be a list of locators`. The default is `[]`: the test has no scope. An answer of the answer key can have a scope of its own (section 7.17). |
| `citation_required` | object | Optional. The rule of the replies that must have a source locator, for the `citation_missing` check (section 8.6). Each name is a dot path in the JSON of a reply, for example `kind`, with at least 1 character in each part. Each value is a string, a number or a boolean. A reply must have a locator if its JSON is an object and the value at each path is the value of the rule: the same string, the same boolean, or the same number. A boolean is not a number. The object has 20 names or fewer, and no text has a lone surrogate. Else the error is `.nookku/config.json: 'citation_required' must be an object of 20 dot paths or fewer, each with a string, a number or a boolean`. The default is `{}`: each reply with a JSON object must have a locator. |
| `citation_required_json` | boolean | Optional. `true` makes each reply that is not a JSON object a `citation_missing` finding, with any `citation_required` rule (section 8.6). It needs `citation_field`. If it is `true` and `citation_field` is empty, the error is `.nookku/config.json: 'citation_required_json' is true, but 'citation_field' is empty, so the check does not run. Set 'citation_field' to a dot path such as sources`. The default is `false`: the check does not examine such a reply. |
| `citation_evidence` | string | Optional. The evidence that resolves a source locator in the `citation_not_read` check (section 8.6, "Citation evidence"): `record` or `app`. With `record`, only a tool result of a record resolves a locator. With `app`, a tool span of the app also resolves one. Else the error is `.nookku/config.json: 'citation_evidence' must be "record" or "app"`. The value `app` needs `citation_field`. If it is `app` and `citation_field` is empty, the error is `.nookku/config.json: 'citation_evidence' is "app", but 'citation_field' is empty, so the check does not run. Set 'citation_field' to a dot path such as sources`. The default is `record`: the check gives the results of Nookku 1.2.0. |
| `transcript_compact` | boolean | Optional. `true` makes `nookku transcript --trace` compact (section 9.2). The default is `false`. |
| `page` | boolean | Optional. `false` stops the start of the chat page with a test (section 5, "Start with the test"). The default is `true`. |
| `record_limit` | integer | Optional. The most bytes of a body that a backend proxy or a model API proxy keeps in its row (sections 7.6 and 7.7). It must be 1 or more. The default is 1048576 (1 MiB). The app and the backend always get all of the bytes. |
| `body_limit` | integer or `"stream"` | Optional. A positive number sets the most bytes of a buffered request body (section 7.6). The default is 67108864 (64 MiB). With `"stream"`, backend proxies stream the request with its framing. Model API and HTTP MCP proxies keep the default buffered limit. Another value, for example `0`, a negative number, a boolean or another string, stops the start. |
| `spec` | list of strings | Optional. The files of the app spec, relative to the project root ([docs/reference/app-spec.md](docs/reference/app-spec.md)). The evaluation prompt names them (section 9.2). The default is `[]`. |
| `egress_ignore` | list of strings | Optional. The hosts that the checks of the egress spans skip, for example the git and package hosts (section 8.8). Each host is a string with at least 1 character, no white space and no lone surrogate. Else the error is `.nookku/config.json: 'egress_ignore' must be a list of host names`. The default is `[]`. |
| `replay_ignore` | object | Optional. The match rules of a recorded replay (section 7.10, "Recorded backends"): an object from a proxy name (a `backend`, `api` or `server` name of the egress answer) to an object with only the optional keys `body`, a list of dot paths in the JSON of the request body, and `query`, a list of names of query parameters. Each list has 50 strings at most, and each string has at least 1 character. Each part of a dot path has at least 1 character. Else the error is `.nookku/config.json: 'replay_ignore' must be an object from a proxy name to {"body": [dot paths], "query": [names]}`. The default is `{}`, an exact match. |
| `persona_runner` | string or list of strings | Optional. The runner of a simulated user (section 7.10, "Simulated user"): `claude-code` (the default) or a declared command, a list of 1 or more strings. Else the reader gives the error `.nookku/config.json: 'persona_runner' must be claude-code or a list of strings`. Nookku has no built-in `codex` runner (#667): `codex exec` has no flag that removes each tool, and the prompt holds the replies of the agent. |

The keys `backends` and `model_api` of nookku 0.5.1 and earlier are not keys now. Nookku keeps no config of the egress of the app: each start finds it (section 7.11). If the file has one of the 2 keys, the reader gives the error `.nookku/config.json has the keys ['backends'] of nookku 0.5.1 and earlier. Nookku now finds the egress of the agent at each start (SPEC.md section 7.11). Remove the keys.`, with the keys that the file has.

The file can also hold the relay keys, for an agent that runs as an HTTP server ([docs/reference/config.md](docs/reference/config.md#relay-keys)). `openai_stream` is a boolean. `tap_url`, `agent_url`, `adapter`, `message_field`, `reply_field`, `openai_model` and `record` are strings. Each other key is unknown.

One reader ([src/nookku/config.py](src/nookku/config.py)) reads the file for `start`, `check`, `init` and the relay, with one rule:

- If the file is not a JSON object, or if it has an unknown key, the reader gives an error. The error text is the same for each command. For an unknown key, it is `.nookku/config.json has unknown keys: ['<key>']. Correct or remove them.`
- If a value does not have the type of its key, the reader gives an error. Each key has one error text, for example `.nookku/config.json: 'models' must be a list of claude-code, codex`. A test checks the URL of each model API from its variable when it starts (section 7.7).
- The tester or the model writes the paths of `spec`, so the reader does not trust them. Each path must be a string with text and with no NUL character, or the error is `.nookku/config.json: 'spec' must be a list of file paths`. The list has 20 paths or fewer ([`SPEC_COUNT`](src/nookku/config.py), a chosen bound), else the error is `.nookku/config.json: 'spec' must have 20 paths or fewer`. A path two times in the list gives `.nookku/config.json: 'spec' has the path '<path>' more than one time`, and 2 paths of one resolved file give `.nookku/config.json: the spec paths '<path>' and '<path>' name the same file`. `start`, `check`, `run`, `mode on` and `init --spec` resolve each path in the project root, after symlinks, and read the file to get its SHA-256. A path outside the project gives the error `.nookku/config.json: the spec file '<path>' is not in the project folder`. A path in the state folder `.nookku/` (or the old `.verbatim-relay/`, in any case) gives `.nookku/config.json: the spec file '<path>' is in the state folder .nookku`. A path that is not a regular file, or a symlink loop, gives `.nookku/config.json: the spec file '<path>' is not a file`. The read opens the file with no follow of a last symlink and checks with `fstat` that it is a regular file, and that it is the file of the check (the same device and inode). Else the error is `.nookku/config.json: the spec file '<path>' changed during the check`. A file that cannot be read gives `.nookku/config.json: cannot read the spec file '<path>': <cause>`. A file of more than 1048576 bytes (1 MiB) gives `.nookku/config.json: the spec file '<path>' has more than 1048576 bytes`. This bound is a chosen value, not a measurement: a spec is text for a model ([`SPEC_LIMIT`](src/nookku/config.py)). Then no test starts, and `init` writes nothing. The cases are in [`conformance/spec/`](conformance/spec/).
- `start` and `check` stop with the error and exit with 1. `mode on` starts no test, keeps relay mode off and exits with 1, also if the file has no entry ([#248](https://github.com/mohanraj00/nookku/issues/248)).
- If the file has no `entry`, or `entry` is empty, `start`, `check`, `run` and the prompt `nookku start` start no test and exit with 1. The text is `.nookku/config.json has no 'entry' command, so the test cannot start. Write the command that starts your agent with: nookku init <relay> --entry "<command>". <relay> is plugin, claude-code or codex.` (`NO_ENTRY` in [src/nookku/config.py](src/nookku/config.py)). If the file has no entry and no `agent_url` after `nookku init <relay>`, `init` ends with the note `Note: .nookku/config.json has no entry, so a test cannot start yet.`, then the same command with `<relay>` and the example `python3 agent.py`. `init` still exits with 0 (`no_entry_note` in [src/nookku/config.py](src/nookku/config.py)).
- In relay mode, the relay blocks each prompt and shows the error. Thus a broken file never lets a prompt reach the model. The plugin and the project hooks run the same relay, so the same rule applies to both.

If `config.json` does not exist, each command has its own result:

- `start` and `check` stop with the error `cannot read .nookku/config.json`, and the reason of the OS, and exit with 1 (`read_config` in [src/nookku/config.py](src/nookku/config.py)).
- `mode on` starts no test and does not switch relay mode on. If relay mode is off, it prints `this project has no .nookku/config.json, so relay mode stays off`, with the fix `nookku init plugin`, and exits with 1 (`_mode_on_refusal` in [src/nookku/cli.py](src/nookku/cli.py)).
- `mode on` does not change the mode file. Thus if relay mode is already on, it stays on, and `mode on` prints `Relay mode is still on, so the relay blocks each prompt`, with the fixes `nookku init plugin` and `nookku mode off`, and exits with 1 ([#357](https://github.com/mohanraj00/nookku/issues/357)). It does not switch relay mode off, because then the next prompt goes to the model. Then the relay blocks each prompt that is not a control prompt (section 5) with the error `relay mode is on, but the config is broken`, and the reason of the OS (`handle` in [src/nookku/kit.py](src/nookku/kit.py)).
- In the Claude Code plugin, a prompt with an attachment does not get this error. The plugin drops it before the command hook, with the attachment refusal of `nookku status --json` (`refuseAttachments` in [plugins/nookku/hooks/register.tsx](plugins/nookku/hooks/register.tsx)).
- `view` uses the default value of each key, so it reads the record `.nookku/relay.jsonl` (`main` in [src/nookku/cli.py](src/nookku/cli.py)).
- `transcript` uses the default value of each key (`transcript_text` in [src/nookku/kit.py](src/nookku/kit.py)).
- The guard has no `tap_url` and no `agent_url` from the config, so it denies no call to them, also not to the default `tap_url` ([#162](https://github.com/mohanraj00/nookku/issues/162)). During a test, it still denies a call to the tap URL of `current.json` (`_guard_config` in [src/nookku/kit.py](src/nookku/kit.py)).

`nookku init` refuses a root in a state folder, for example a test folder, and writes nothing. The match ignores case and also finds the old folder `.verbatim-relay`. It also finds a state folder by its marker file `nookku-state`, which `init` and `start` write, for example in the target of a `.nookku` symlink. It finds a test folder by its `manifest.json`, also a copied test folder, and names the project root of the manifest. It checks the root as given and the resolved root. `nookku init` keeps each key of an existing file. It changes only the keys of the flags that the tester gives, and it prints the changed keys and the kept keys. A new file gets each key, with its default value if no flag gives it. The merged file must pass the rule of this section. If the existing file or the hook file breaks the rule or is not valid JSON, `init` writes nothing. `init` replaces only its own hooks in the hook file, and it keeps each other hook, also one in the same group.

`nookku check` runs a short test with one message, the value of `check_message`. The relay record of the check has this message in `said`. The check passes if the entry sends a reply, if the audit of the test is clean, and if the tap identifies at least one model session and finds its session file for each harness in `models`. If the tap times out after stray lines (section 4.2), the check also gives the fix for them.

After the end of the test, the check reads `audit.json` in the test folder (section 7.2). If its exit code is not 0, the check fails. It names each error of the audit and each break, with the line numbers and the fix. For an `unparsed` row of a stray line, the fix is the fix of section 4.2: use `nookku.agent.serve()` or write logs to stderr. If the audit has 2 or more errors of stray lines, the check names them in one problem: the count, the first 3 lines and the fix. The check gives this fix one time only. If `audit.json` is missing or is not valid, the check fails and says so.

### 7.2 Start and end

`start` needs an egress answer (section 7.11): the fresh answer of `nookku register`, or the answer that a replay gives. With no answer, no test starts and relay mode does not change. `start` creates the test folder and starts the bridge, a background process that runs the tap in stdio mode. The bridge writes `.nookku/current.json` with the test id, the test folder, the tap URL, the tap token `tap_token` (section 4.2), its own pid and the string `pid_start`. The file has mode `0600`, because it holds the token. Then `start` switches relay mode on. With an entry, relay mode is the file `.nookku/mode` for both relays, so it survives a restart of the harness or a reload of the plugin.

`pid_start` is the start time of the bridge process. The OS can give the pid of a stopped process to a new process, so the pid and `pid_start` together identify the bridge. On Linux, `pid_start` is `proc:` and field 22 of `/proc/<pid>/stat`. On other systems, it is `ps:` and the output of `ps -o lstart= -p <pid>` with `TZ=UTC0` and `LC_ALL=C`, with each run of spaces as one space. A reader compares the value only for equality. If the bridge cannot read its start time, it does not start.

If no process with the pid runs, or if the start time of that process is not `pid_start`, the test does not run. Then `start`, `end` and `status` remove `current.json`, and `end` sends no signal to the process.

`end` switches relay mode off and stops the bridge. If a harness session sends the prompt that ends the test, `end` writes its id to `.nookku/ending.json`. The bridge adds that id to the tester's sessions, so it never takes the session that ends the test, and then evaluates it, as a session of the app. The bridge then:

1. Closes the entry's stdin and waits 5 seconds. Then it stops the process group, first with SIGTERM and after 5 more seconds with SIGKILL. When the entry exits in one of these steps, each other process of its group gets SIGKILL (section 4.2), and the bridge waits until the group has no process, for 2 seconds at most. The bridge records how the entry ended in the manifest key `entry_exit` (below). Then it stops the OTLP receiver (section 7.5), after no request came for 0.5 seconds or after 2 seconds, the backend proxies (section 7.6) and the model API proxies (section 7.7).
2. Identifies the Codex sessions (section 7.3). If `relay.jsonl` is invalid, the bridge does not know each tester session, so it identifies no Codex session and writes the error to `bridge.log`.
3. Copies the session file of each identified model session into `sessions/` in the test folder.
4. Writes the end time and the tester's harness sessions into the manifest.
5. Builds the trace (section 8): `trace.jsonl` and `findings.json`. Then it writes `performance.json` (section 8.7), adds the outcomes of the proofs to `simulated_user.json` if the persona file has proofs (section 7.10), and writes `verdict.json` (section 7.14). If the trace, `performance.json` or `verdict.json` fails, the bridge writes the error to `bridge.log`, and the test still ends.
6. Writes `audit.json`: the audit of `tap.jsonl` against `relay.jsonl` (section 3), in the form of `nookku audit --json`. If the audit fails, the bridge writes the error to `bridge.log`.
7. Writes the seal (section 7.4). If the seal fails, the bridge writes the error to `bridge.log`.
8. Removes `current.json`.

`end` waits up to 120 seconds for the bridge to stop. Then it stops the bridge with SIGKILL.

A bridge can stop before it ends the test, for example after SIGKILL or a restart. Then the manifest of the test has no `ended` time. If no test runs, a test with no `ended` time that started 30 seconds or more ago is a stopped test. A new test does not change this. `end` then finishes the folder of the stopped test with the greatest `started`. `check` and `run` end only their own test, so they do not finish another test. After `end` stops a bridge with SIGKILL, it also finishes the folder of that test if the folder has no `ended` time, no `audit.json` or no seal. If a process of the entry's process group still runs, `end` first stops the group, with SIGTERM and after 5 seconds with SIGKILL. `entry_pid` and `entry_pid_start` identify the entry, as `pid` and `pid_start` identify the bridge. At the start, the bridge writes `.nookku/runs/<test-id>.json` with `test` and `dir`, the absolute path of the test folder, with mode 0600. After the entry starts, the bridge adds `entry_pid` and `entry_pid_start` to this file, and then to the manifest. `end` finishes a stopped test only if this file names the test and its folder, and it reads the entry only from this file. Thus a manifest in a tests folder that another user can write never makes `end` send a signal (#457). A test of Nookku 0.5.5 or older has no such file. `end` then reads the entry from the manifest only if the test folder is in `.nookku/tests`. If no file names the entry, `end` sends no signal and writes this to `bridge.log`. The entry starts in its own process group, so `entry_pid` is the group id. If a process with another start time has `entry_pid`, `end` sends no signal. If no process has `entry_pid`, the OS can have given the pid, and thus the group id, to a new process. Then `end` sends a signal to the group only if each process of the group has `NOOKKU_TEST_ID` with the id of this test in its environment (section 6.1). Only Linux lets `end` read the environment of a process, so on other systems this check fails. If the check fails, `end` sends no signal. It still finishes the folder, and prints a warning to stderr and to `bridge.log` that names the pids of the group and the command `nookku verify <test-id>`. Then `end` writes `ended`, the time of this step, and `killed: true` into the manifest. Then it does steps 5 to 7 from the records that exist, and writes each error to `bridge.log`. It does not identify or copy model sessions. A test that started less than 30 seconds ago can still be in its start, so `end` does not finish it. `status` names such a stopped test, its folder, and the command `nookku end`. The prompt `nookku status`, the status line of the plugin and the `status` tool of `nookku mcp` give the same text. The status line puts it on one line. `nookku status --json` also gives the key `stopped`, with `test` and `folder` of the stopped test, or `null` (#396).

A test with `entry_trust` and no `ended` time is not a stopped test. If its gate process stops before the end, `end` skips it. The test has no seal and is in no result. In both modes the bridge writes its progress lines to `bridge.log` in that test's folder.

The test folder, in the tests folder (section 7), by default `.nookku/tests/`:

```text
<tests folder>/<test-id>/
  manifest.json  relay.jsonl  tap.jsonl  app.log  bridge.log
  otel.jsonl  backend.jsonl  model_api.jsonl  mcp.jsonl  .mcp-closed  database.jsonl  trace.jsonl  findings.json  performance.json  verdict.json  audit.json  seal.json  report.md  denied.jsonl
  sessions/claude-code/<session>.jsonl
  sessions/codex/<rollout file>
  spec/<n><suffix>
```

`manifest.json` holds the test id, the project root, the entry, the models, the start and end times, the versions of Nookku, Claude Code and Codex, the SHA-256 of each configuration file in `.nookku/`, `policy`: the value of each policy key (section 7.9), `trace`: the value of each config key of the trace checks (`repeated_reply`, `model_reply_field`, `model_reply_match`, `citation_field`, `citation_prefix`, `citation_scope`, `citation_required`, `egress_ignore`, only if it is `true`, `citation_required_json`, and, only if it is `app`, `citation_evidence`, sections 8.6 and 8.8), the tester's harness session ids, and `codex_gate`: the result of the Codex hook gate at the start and at the end of the test (section 7.8). `entry_name` is the name of the entry in `entries`, or `null` for the default entry. `script` is `null`, or for a scripted test `source`, the absolute path of the script file, `file`, the name of its copy, and `sha256`, the SHA-256 of the copy (section 7.10). `persona` is `null`, or for a test with a simulated user `source`, the absolute path of the persona file, `file`, `persona.json`, and `sha256`, the SHA-256 of the copy (section 7.10). `egress` holds the egress answer of the test (section 7.11): `registered`, the Unix time of the answer, `answer`, the answer as the tester accepted it, `unseen`, the names of the parts that no proxy and no driver trace sees, `driver`, the names of the databases that the driver trace records, `proxies`, the URL of the proxy of each part that has one, by its name (`stdio` for a stdio MCP server, section 7.12), `sslmode`, the `sslmode` of each Postgres proxy to its database, by its name (section 7.13), and `receiver`, the URL of the OTLP receiver (section 7.5) or `null`. `spec` is the list of the files of the app spec (section 7.1): for each file, `path`, the path as the config gives it, and `sha256`, the SHA-256 of the file at the start of the test. The list is empty if the config has no `spec`. Before it writes the first manifest, the bridge copies the bytes of each spec file into the test folder, from the same read that gives the SHA-256. The copy of file `n` (from 1, in the order of `spec`) is `spec/<n><suffix>`. `<suffix>` is the text from the last `.` of the last part of `path` (after the last `/`), if that `.` is not the first character and the text is a `.` and 1 to 16 ASCII letters and digits. Else `<suffix>` is empty. For example, `docs/APP_SPEC.md` as the first file gives `spec/1.md`, and `RULES` as the second file gives `spec/2`. The manifest gets `spec_copies: true`. A manifest of Nookku 0.5.4 or older has no `spec_copies`, and its test folder has no copies. The seal covers the copies (section 7.4). The evaluation reads the copies, not the files in the project (section 9.2). Thus a change of a project file after the start does not change the spec of the test. The cases are in [`conformance/spec_copy/`](conformance/spec_copy/). `trace_points` is the list of the rows of the `Trace points` table of the spec files ([docs/reference/app-spec.md](docs/reference/app-spec.md#trace-points)), in the order of the files: for each row, `name`, `source` and `when`, the text of its cells. A `Trace points` section starts at a heading of any level (0 to 3 spaces, then 1 to 6 `#` characters) with the text `Trace points`, with no closing `#` characters, in any case. The section ends at the next heading. The bridge skips each line of a fenced code block (0 to 3 spaces, then 3 or more `` ` `` or `~` characters, up to a line of 0 to 3 spaces and the same character, as long or longer, with only white space after it, or to the end of the file). The bridge reads the first table of the section, up to the next line that is not a table row or the start of a fenced code block. A table row is a line with a `|` that has no `\` before it. The `|` at the start and at the end of a row are optional. The header row of the table must have the columns `Name`, `Source` and `When`, in any order, and it can have more columns. The bridge removes each backtick from the header cells. A row with another count of cells than the header, or with an empty `Name`, is not a trace point. A `\|` is a `|` in a cell, and the bridge removes each backtick from `Name` and `Source`. Bytes of a file that are not UTF-8 become U+FFFD. The bridge keeps 200 trace points at most from all files. The list is empty if no spec file has a valid row. `trace_points_unread` is the list of the parts of a `Trace points` section that are not trace points: for each part, `file`, the path of the spec file, `line`, the line number from 1, and `problem`. The parts are: a section with no table that has the 3 columns (the line of the heading), a table with no rows (the line of the heading), a row with another count of cells, a row with an empty `Name`, and the first row after the 200th trace point. The list holds 200 parts at most, in the order of the files and the lines. The part of the first row after the 200th trace point is always the last part. If there are more parts, the last kept part before it has the `problem` `This part and <count> more parts of the sections are not trace points.`, where `<count>` is the count of the parts that the list does not hold. The cases are in [`conformance/trace_points/`](conformance/trace_points/). `check` is `true` for a test of `nookku check`, else `false`. The bridge writes it in the first manifest, before the entry starts, so it is also in the manifest of a check that stops before its turn (section 9.1). `entry_pid` and `entry_pid_start` are the pid and the start time of the entry, which the bridge writes after the entry starts. `entry_exit` tells how the entry ended (below, "The end of the entry"). `killed` is `true` if `end` finished the folder after the bridge stopped. A manifest with no `killed` is a test that its bridge ended. `test_key` is the alias, the base URL and the model of the gateway key of the test, or `null` (section 7.16). It never holds the key. `answer_key` is the record of the answer key of the app spec, or of the key of a gate test with the key `answers` (section 7.15), or `null` (section 7.17). `approvals` holds the rows of the `Approvals` sections of the app spec (section 7.18). `compared_records` holds the rows of the `Compared records` sections of the app spec (section 7.23). `retrieval` holds the row of the `Retrieval` section of the app spec, or `null` (section 7.17). `replay` is the base test and the SHA-256 of each copied base file of a recorded replay, or `null` (section 7.10). After the entry stops, the bridge also copies the key file into the test folder as `answer_key.json`. `start_failed` is `true` if the entry did not start, or exited in its start check. Then the bridge writes `ended`, the time of the failure, and `start_failed: true` into the manifest before it exits. Such a test is not a stopped test, and it gets no evaluation (section 9.1). It has no audit and no seal. A manifest with no `start_failed` is a test whose entry started.

**The end of the entry.** An entry can answer each message and then fail, for example when it writes its last receipt after the end of its stdin (#861). The manifest key `entry_exit` is `null` if Nookku does not know how the entry ended, else an object with these 3 keys:

| Key | Type | Meaning |
|---|---|---|
| `code` | integer or `null` | The exit code of the entry. `null` if a signal ended it. |
| `signal` | string or `null` | The name of the signal that ended the entry, for example `SIGKILL`, or its number as text if it has no name. `null` if the entry exited with a code. |
| `stopped_by` | string or `null` | The last signal that Nookku sent to the entry while it ran: `SIGTERM` or `SIGKILL`. `null` if Nookku sent no signal, so the entry ended by itself. |

The entry failed at its end if `stopped_by` is `null` and `code` is not 0. An entry with a `stopped_by` did not fail by itself, with each `code` and `signal`: Nookku stopped it after the wait of step 1, or after a timeout of a turn (section 4.2). Thus an entry that needs more than 5 seconds to fail after the end of its stdin gives no failure. `entry_exit` is `null` from the start of the test until step 1. It stays `null` if the bridge stopped before step 1, if the entry did not start, and in untrusted entry mode, where the entry runs behind another process. Nookku never writes the code 0 for a code that it does not know. A manifest of Nookku 1.3.0 or older has no `entry_exit`. `nookku run` prints the end of an entry that failed, and it prints that the exit code is not available if `entry_exit` is `null`.

For an untrusted gate test, the stop and the copy of session and state files follow section 7.15. The manifest names the copied paths before the seal. If the bridge detects a stdio MCP recording error, it puts the first reason in the string `mcp_stdio_error` before it builds the verdict (section 7.12). The verdict puts this reason in `problems` and fails with any limits.

### 7.3 Model sessions

The harness binary writes each model session of the app to a session file. The tap identifies these sessions. It does not change them.

- **Claude Code.** During the test, the tap reads `~/.claude/sessions/<pid>.json` (under `CLAUDE_CONFIG_DIR` if it is set) twice each second. If the pid is the entry or one of its descendants, the tap writes a `model_session` row with `inferred: false`. The session file is `~/.claude/projects/<folder>/<session>.jsonl`. The tap ignores a file that is not a JSON object, and a `sessionId` that is not a plain file name: 1 to 128 characters, an ASCII letter or digit first, then ASCII letters, digits, `.`, `_` and `-`. A `sessionId` with `/`, `..` or a glob character can name a file outside the session folder, and the end of the test copies the session file into the test folder.
- **Codex.** At the end, the tap reads the first line of each rollout file in `~/.codex/sessions/` (under `CODEX_HOME` if it is set) that changed during the test. If its `cwd` is the project root or a folder in it, and its id is not a session of the tester, the tap writes a `model_session` row with `inferred: true`.

The harness binary writes the session files, and their format can change between harness versions. The record is independent of the app, but not of the harness.

### 7.4 Seal

The seal shows if a file of the test folder changed after the end of the test. It does not stop the change.

`seal.json` is a JSON object:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | The seal version, `1`. |
| `test` | string | The test id. |
| `sealed` | number | The Unix time of the seal. |
| `files` | object | For each sealed file, its path in the test folder (with `/`) and the SHA-256 of its bytes (lowercase hex). |
| `copy` | boolean | True if the bridge wrote the copy. |

- The seal does not contain `report.md`, `bridge.log`, `seal.json` and `denied.jsonl`, because these files change after the end.
- The seal accepts only regular files and folders in the test folder. This rule also applies to `app-state/` and to the files that change after the end. A symbolic link, a Windows reparse point or a special file stops the seal. The seal checks the type of each open file before it reads the bytes.
- The seal contains the side files of the attachments in `tap.attachments/` and `relay.attachments/` (section 2.4).
- The seal covers the stdio rows in `mcp.jsonl`. In untrusted mode the bridge finishes the stdio record after the proven stop of the entry account and before the trace and the seal (section 7.12).
- The seal contains `notes.jsonl` (section 2.3), the notes of the tester. The page server writes no note after the end of the test begins, so a change to `notes.jsonl` after the end breaks the seal. The case is `changed_notes` in `conformance/seal/`.
- The bridge also writes a copy, with the same fields and `copy: true`, to `~/.nookku/seals/<test-id>.json` (under `NOOKKU_HOME` if it is set). If it cannot write the copy, for example in a sandbox, `seal.json` has `copy: false`.
- If no copy is in `~/.nookku/seals/` but a copy is in `~/.verbatim-relay/seals/` (under `VERBATIM_RELAY_HOME` if it is set), the copy of verbatim-relay 0.3.x and earlier is the copy.

If `gate run`, `differential run` or a refused `start` cannot write the seal, the command prints the cause on stderr and exits with 1.

`nookku verify [TEST] [--json]` compares the folder with the seal, and the seal with the copy. If `seal.json` does not exist, the copy is the seal. The result:

| Field | Meaning |
|---|---|
| `sealed` | `seal.json` exists and is valid. |
| `changed` | The sealed files with a different SHA-256. |
| `missing` | The sealed files that do not exist. |
| `added` | The files that are not in the seal and not in the list of files that change after the end. |
| `copy` | `same` or `different`: a copy exists, and it has, or does not have, the same `v`, `test`, `sealed` and `files`. `verify` always compares an existing copy, also when `seal.json` has `copy: false`. `missing`: no copy exists, and `seal.json` has `copy: true` or does not exist. `none`: no copy exists, and `seal.json` has `copy: false`, or no seal exists. |
| `error` | Present if the tree is unsafe. Also present if the folder is missing and `verify` has a seal or a copy. The message gives the cause. The lists are empty when the check stops. |
| `intact` | `sealed` is true, `error` is absent, the 3 lists are empty, and `copy` is `same` or `none`. |

The Python function `seal.verify` raises other `OSError` exceptions from the folder check, for example if it cannot read a sealed file.

`verify` exits with 0 if `intact` is true, and with 2 if it is false. `nookku transcript --trace` shows the result in its first line, or in its second line if a record is not valid (section 9.2).

`nookku verify` and `nookku trace` refuse symbolic links, Windows reparse points and special files, also in a folder with no seal.

`nookku trace` rebuilds `trace.jsonl`, `findings.json`, `performance.json` and `verdict.json`. If a seal or a copy exists, it rebuilds them only if each other sealed file agrees with the seal, `seal.json` exists, and the copy is not `different` or `missing`. Then it writes the new SHA-256 of the 4 files to the seal and to the copy. A test of Nookku 0.5.3 or earlier has no `performance.json`, and a test of Nookku 0.5.6 or earlier has no `verdict.json`, so the rebuild adds them to the seal. If `nookku trace --gateway` writes `gateway.jsonl` (section 8.9), the rebuild also writes its SHA-256 to the seal and to the copy.

`nookku adjudicate` adds a row to `adjudications.jsonl` and writes `verdict.json` again (section 7.17). It does this only if the seal is intact. Then it writes the SHA-256 of the bytes that it wrote for the 2 files to the seal and to the copy. It writes no seal if a sealed file of the folder changed during the command.

`nookku evaluation` writes `evaluation.json` and `verdict.json` again (section 9.4), with the same rules and the same code as `nookku adjudicate`.

The conformance cases in `conformance/seal/` test `verify`.

A sealed refusal record of a refused start (section 7.8) is a folder of the tests folder with the same seal and the same copy. `verify` takes its id and checks it with the same rules. The first word of its text line is `Refusal record`, not `Test`. The conformance cases in `conformance/refusal/` test it.

### 7.5 OTLP receiver

During a test, the bridge runs an OTLP/HTTP receiver on `127.0.0.1` at a free port, before it starts the entry. It gives the entry these environment variables, and they replace the values that the entry has:

| Variable | Value |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | The URL of the receiver. |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` |
| `OTEL_TRACES_EXPORTER`, `OTEL_LOGS_EXPORTER` | `otlp` |
| `OTEL_METRICS_EXPORTER` | `none` |
| `OTEL_BSP_SCHEDULE_DELAY`, `OTEL_BLRP_SCHEDULE_DELAY`, `OTEL_LOGS_EXPORT_INTERVAL`, `OTEL_TRACES_EXPORT_INTERVAL` | `500` |
| `CLAUDE_CODE_ENABLE_TELEMETRY`, `OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS` | `1` |

The config key `otel: false` stops the receiver and these variables.

The receiver takes `POST /v1/traces` and `POST /v1/logs` with `application/json` or `application/x-protobuf`, also with `Content-Encoding: gzip`. It reads the protobuf messages of opentelemetry-proto v1, and skips the fields that it does not know. It answers `POST /v1/metrics` with 200 and drops the body. It answers other paths with 404, and a body that it cannot read with 400.

The receiver writes `otel.jsonl` in the test folder: one JSON object on each line, in the order of the requests. It writes each lone surrogate in a string as its escape text (section 2).

- **`span`**: `v` (`1`), `type`, `received` (Unix time), `service` (the `service.name` of the resource), `resource` (its attributes), `scope` (the scope name), `trace_id`, `span_id` and `parent_span_id` (lowercase hex, or `null`), `name`, `start` and `end` (Unix time), `attributes`, `events` (each with `time`, `name` and `attributes`), and `status` (`code`: 0 unset, 1 ok, 2 error; `message`).
- **`log`**: `v`, `type`, `received`, `service`, `resource`, `scope`, `time` (the record time, or the observed time if the record time is 0), `event_name` (the `event.name` attribute, or the `eventName` field), `severity`, `body`, `attributes`, `trace_id` and `span_id`.
- **`error`**: `v`, `type`, `received`, `path` and `detail`, for a body that the receiver could not read.

An attribute value is a string, a boolean, an integer, a number, a list, an object (a key-value list) or a base64 string (bytes). Before it writes a row, the receiver:

- removes each attribute whose key starts with `user.` or `organization.`, or contains `email` (in any case), at each level;
- drops each span of a harness: a resource with the `service.name` `claude-code`, or a `service.name` that starts with `codex`;
- keeps a log record of a harness only if the last part of its event name (after the last `.`) is `user_prompt`, `tool_decision`, `tool_result`, `assistant_response` or `api_error`.

The conformance cases in `conformance/otlp/` test the receiver.

### 7.6 Backend proxies

A backend is a service that the app calls over HTTP, for example a stock service. The app reads the URL of the backend from the environment variable `env`. The entry can also give that URL to an app that reads it from a file.

The egress answer of the test names each backend with its `name`, its variable `env` and its upstream `url` (section 7.11). `nookku register` and the start check each value with the rule of section 7.11.

During a test, the bridge runs one proxy for each backend of the egress answer, on `127.0.0.1` at a free port, before it starts the entry. It gives the entry the URL of the proxy in the variable `env`, in place of the value that the entry has.

- The proxy forwards each request to `url`: the method, the path and the query after the path of `url`, the headers, and the body. It sends each header of the app once, in its order, except `Host` and the hop-by-hop headers. The app does not know that it speaks to a proxy, so `Proxy-Authorization` goes to the backend. The proxy adds only `Host` and `Content-Length`. A request body with `Transfer-Encoding: chunked` goes to the backend with a `Content-Length`.
- It sends the response of the backend back to the app with no change: the status, the headers except the hop-by-hop headers (`Proxy-Authenticate` goes through), and the body. It sends the status and the headers first, then each part of the body when the part comes. If the backend gives a chunked body, or no `Content-Length` that is one count of 0 or more, the proxy sends the body to the app with `Transfer-Encoding: chunked`, and no `Content-Length`. Thus the length that the app gets always agrees with the bytes that follow it. A response with no body (to `HEAD`, or with status 204 or 304) keeps the `Content-Length` of the backend. An `HTTP/1.0` client does not read chunks. Thus, with no such length, it gets the body with no framing, and the proxy closes the connection at the end of the body.
- The proxy keeps only the first `record_limit` bytes of a response for its row (section 7.1). It counts `size` and `sha256` of all the bytes as they come. Thus a large response does not use the memory of the test, and each byte still goes to the app, also after the limit.
- If the backend stops during the body, the row gets the error `the stream stopped: <reason>`, and the proxy closes the connection to the app. If the app goes away, the proxy reads the rest of the response for the record.
- If the backend does not answer, the proxy sends status 502 to the app.
- Each network egress proxy accepts up to 64 open app connections at a time ([`connection_limit`](src/nookku/proxy_socket.py)). I chose this cap to bound the workers and sockets of a proxy. Idle connections count. An HTTP proxy refuses a connection over the cap with status 503 and closes it. It starts no worker, reads no request and sends nothing upstream. The refusal has a JSON body with an `error` text. The proxy writes a `connection_refused` row with `v`, `type`, `ts`, `backend` (or `api` for a model API, or `server` for MCP), `status` and `error`. The error is `the proxy has too many open connections (at most <count>)`. The trace readers count this row in `ignored`, not as a call. An app can connect again after a slot opens.
- The proxy reads at most `body_limit` bytes of a request body (section 7.1), because it holds all of the body before it forwards it. The default is 67108864 (64 MiB). This default is a chosen value, not a measurement ([`BODY_LIMIT`](src/nookku/backend.py)). If the `Content-Length` is larger, the proxy reads no byte of the body. If a chunked body becomes larger, the proxy stops its read. In both cases, it sends status 413 to the app. If the `Content-Length` is not one count of 0 or more (one value of digits only), if a chunk is not valid, or if the body stops before its end, the proxy sends status 400 to the app. The proxy forwards no byte of a refused request to the backend. The status 413, 400 or 503 (see below) has a JSON body with an `error` text. The row gets the error `the proxy refused the request: <reason>`, with `request_body` `null`. The refusal has the header `Connection: close`.
- The proxies of one test (the backend proxies, the model API proxies and the MCP proxies over HTTP) hold at most 4 × `body_limit` bytes of request bodies at one time, 268435456 (256 MiB) by default. A body takes its bytes before the proxy reads them, and gives them back after the proxy sends the body to the backend or refuses it. Thus many parallel requests do not use more memory than this bound. If a body with a `Content-Length` does not fit, the proxy reads no byte of it. If a chunk of a chunked body does not fit, the proxy stops its read before that chunk. In both cases, the proxy sends status 503 to the app, with the reason `the proxies hold too many bytes of request bodies (at most <bytes>)`, and forwards no byte of the request. The app can send the request again later. This bound is a chosen value, not a measurement ([`BODIES_TIMES`](src/nookku/backend.py)).
- The proxy reads and drops the trailer lines after the last chunk of a chunked body. It refuses a body with more than 100 trailer lines, or with a trailer line longer than 65536 bytes, with status 400. 100 is the count of header lines that the Python `http.server` accepts ([`TRAILERS`](src/nookku/backend.py)).
- The extensions of all chunk size lines in a request can have at most 65536 bytes in total, including the semicolon of each extension ([`CHUNK_EXTENSIONS`](src/nookku/backend.py)). I chose this bound to limit the work of reading chunk extensions. The proxy refuses a body above this limit with status 400.
- If a request has `Expect: 100-continue` and uses `Content-Length` framing, the proxy checks the length and reserves the body bytes from the shared budget before it sends `100 Continue`. An invalid length, a length above `body_limit` or a body that does not fit in the budget gets the final refusal at once. A chunked request still takes bytes from the budget one chunk at a time. The [refusal cases](conformance/proxy/refusals.json) cover the limits.
- After it sends a refusal, the proxy reads and drops the rest of the body while the app still sends it. It keeps no dropped byte. Thus the app can read the refusal after it sends all of its body, and the close does not reset the connection first. The drain ends at the end of the `Content-Length`, at the end of the connection, after 1 second with no byte, or after the larger of 256 MiB and 4 × `body_limit`. These bounds are chosen values, not measurements ([`DROP_BYTES`](src/nookku/backend.py)). Then the proxy closes the connection.
- At the end of the test, the bridge stops the proxies after it stops the entry. It waits up to 10 seconds for each call that did not end. For each call that is still open after that time, the proxy writes a row with the error `the test ended before the backend answered`. If the app already has the status of that call, the row has the status, the headers and the bytes that came, with the error `the test ended before the stream ended`. After that, the proxy writes no row and sends status 503 for each new request. Thus each call has its row before the trace and the seal.
- The proxy speaks HTTP to the app. It speaks HTTP or HTTPS to the backend, as `url` says.

**Streamed requests.** With `body_limit: "stream"`, a backend proxy forwards the request body in bounded reads as the bytes come. A fixed-length body keeps its `Content-Length`. A chunked body keeps its chunk size lines, extensions, payload, ends and trailers. The proxy checks framing before it sends any headers upstream. It refuses a request with both `Content-Length` and `Transfer-Encoding`, or with a transfer coding other than a single `chunked`, with status 400. The chunked path requires CRLF framing and applies the trailer and chunk extension limits above. The proxy forwards each chunk size line as it came, so the size must be hex digits only, with no space before or after it. An extension cannot have a control byte other than a tab. The proxy refuses another size line with status 400 and does not forward it. The buffered path still drops trailer lines. The stream does not use the budget for buffered bodies. With `"stream"`, the limits above that use `body_limit` use the default 67108864 (64 MiB) in its place: the body limit of the model API and HTTP MCP proxies, the shared budget of 4 × 64 MiB (256 MiB), and the drain after a refusal. The proxy keeps up to `record_limit` bytes of payload and counts `size` and `sha256` of the payload, with no chunk framing in the count or hash.

If the app stops or sends invalid chunk framing, the proxy closes the upstream connection and sends status 400 when it can. The backend can already have the prefix. The row has the error `the request stream stopped: <reason>`. An incomplete upload row has `cut: true` and the size and hash of the payload that the proxy read from the app. If the backend connection fails during the upload or the test ends before the upload finishes, the row keeps the payload read so far with the applicable backend or test error. See the [upload case](conformance/proxy/stream-upload.json).

The proxy writes one row to `backend.jsonl` for each call:

| Field | Meaning |
|---|---|
| `v`, `type` | `1`, `"call"` |
| `backend` | The `name` of the backend. |
| `started`, `ts` | The Unix times when the request came and when the call ended. For a complete response, `ts` is the time when the last part with bytes came to the proxy, before the proxy sent that part to the app. For a response with no bytes in the body, it is the time before the proxy sent the headers. Thus an app that has the answer always ends its turn at `ts` or later. If the call has an `error`, `ts` is the time of the error. |
| `method`, `path`, `query` | The request line from the app. `query` is `null` if the path has no `?`. The proxy removes the values of secret query parameters from `query` (see below). |
| `request_headers`, `response_headers` | The headers as a list of `[name, value]`, in their order. `response_headers` is `null` if the backend did not answer. |
| `request_markers`, `response_markers` | Only if a secret value that the proxy removed has the form of a marker of an access group (section 7.22). A sorted list with the SHA-256 of each such text. `request_markers` is for the headers and the query of the request, and `response_markers` is for the headers of the response. |
| `request_body`, `response_body` | An object: `size`, `sha256` (of the bytes), `cut`, and `text` (UTF-8) or `base64`. For a `gzip` or `deflate` body, `text` is the decoded body, and `decoded` names the encoding. The proxy decodes at most `record_limit` + 1 bytes, so a small body that decodes to many bytes does not use the memory of the test. If the decoded body is longer than `record_limit` (section 7.1), `text` or `base64` holds its first `record_limit` bytes, and `cut` is `true`. If a response is longer than `record_limit`, `text` or `base64` holds its first `record_limit` bytes as they came, with no decoding and no `decoded`, and `cut` is `true`. If the cut splits a UTF-8 character, `text` ends before that character. `size` and `sha256` are always of all the bytes that went to the app or the backend. `response_body` is `null` if the backend did not answer. `request_body` is `null` if the proxy refused the request. |
| `status` | The status of the backend, or `null`. |
| `response_length` | Only for a response with no body: a `HEAD` request, or the status 204 or 304. The `Content-Length` of the backend, which the proxy sends to the app, or `null` if the backend sent none. |
| `error` | `the backend did not answer: <reason>`, `the proxy refused the request: <reason>`, `the stream stopped: <reason>`, `the test ended before the backend answered`, `the test ended before the stream ended`, or `null`. |
| `replay` | Only in a recorded replay (section 7.10): the line of the matched base call and the miss. |

A refused connection has only these fields:

| Field | Meaning |
|---|---|
| `v`, `type` | `1`, `"connection_refused"` |
| `backend`, `api` or `server` | The name of the backend, model API or MCP server. Only the field for that proxy is present. |
| `ts` | The Unix time when the connection was refused. |
| `status` | `503` |
| `error` | `the proxy has too many open connections (at most <count>)` |

Before it writes a row, the proxy removes the secret values. A header name or a query parameter name is secret if it is `Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie`, `auth` or `sig`, or if it contains `key`, `token`, `secret`, `password` or `signature`. The rule ignores case.

- For each secret header, the proxy replaces the value with `<removed>`.
- For each secret query parameter, the proxy keeps the name and the `=`, and removes the value. For example, `sku=mug&api_key=toy-123` becomes `sku=mug&api_key=`. Each parameter and each `&` stays in its order. The proxy splits the query only at `&`.
- The rule reads the name after it decodes `+` and the `%` escapes, for example `api%5Fkey`. The record keeps the name as it came.
- A parameter with no `=` stays as it came.
- Before it removes a value, the proxy looks for the form of a marker in the comparison form of the value (section 7.22). It records the SHA-256 of the text, in capital letters, and never the text, because a credential can have the same form by chance.

The secret headers and the full query still go to the backend, and the secret headers go to the app. The proxy does not change the bodies in the record. It writes each lone surrogate in a string of a row as its escape text (section 2). The bytes that it forwards do not change.

### 7.7 Model API proxies

An app can call a model API directly with an SDK, with no harness session. During a test, the bridge runs one proxy for each model API of the egress answer (section 7.11), on `127.0.0.1` at a free port, before it starts the entry. The answer gives the API, the variable `env` and the upstream `url` or `null`. The SDK of each API reads its default variable, and the default URL applies:

| API | Default variable | URL if the variable has no value |
|---|---|---|
| `anthropic` | `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` |
| `openai` | `OPENAI_BASE_URL` | `https://api.openai.com/v1` |

The proxy forwards to the `url` of the answer, else to the value that the bridge has in the variable `env`, else to the URL of the table. A `url` in the answer is necessary if the tester's harness also reads the variable, for example Codex and `OPENAI_BASE_URL`. It gives the entry the URL of the proxy in the variable `env`. A value that is not an `http` or `https` URL with a host, or that has a port that is not valid, stops the start of the test. `nookku register` refuses such a `url` in the answer and writes nothing (section 7.11).

- The proxy forwards each request as a buffered backend proxy does (section 7.6). With `body_limit: "stream"`, the model API proxy still uses the default numeric limit.
- It removes the values of secret headers and secret query parameters from the row as a backend proxy does (section 7.6).
- It writes each lone surrogate in a string of a row as its escape text, as a backend proxy does. For example, a JSON response can escape a lone surrogate in the text of `result`.
- It sends each part of the response to the app when the part comes, also for a streamed (SSE) response, as a backend proxy does. It keeps only the first `record_limit` bytes of a response for its row (section 7.1).
- If the API stops during the body, also before the end that its `Content-Length` gives, the row gets the error `the stream stopped: <reason>`, and the proxy closes the connection to the app. If the app goes away, the proxy reads the rest of the response for the record.
- At the end of the test, the proxy waits for open calls as a backend proxy does.

A harness that the app uses, for example the Agent SDK, also reads these variables. Thus its calls also go through the proxy. The proxy finds a harness call by the start of its `User-Agent`: `claude-cli` or `claude-code` for `claude-code`, and `codex` for `codex`. A harness call holds the harness's own instructions. Thus its row keeps only the `size`, `sha256` and `cut` of each body, with `omitted: true`, and its `result` is `null`. Claude Code 2.1.296 also sent `HEAD /api/hello` with the User-Agent of its runtime, `Bun/1.4.3`, and no body ([data](proofs/model-api/hello.json), [method](scripts/proof_api_hello.py)). This call is not a model call, and the trace does not keep it (section 8.4).

The proxy writes one row to `model_api.jsonl` for each call, with the fields of a `backend.jsonl` row (section 7.6), and with these changes:

| Field | Meaning |
|---|---|
| `api` | The API name, in place of `backend`. |
| `harness` | `claude-code` or `codex` for a harness call, else `null`. |
| `stream` | `true` if the `Content-Type` of the response is `text/event-stream`. `null` if the API did not answer. |
| `result` | The result of a model call, or `null` for another path or a harness call. |
| `questions` | Only in the row of a `/decisions` call that is not a harness call. The questions of the request, from the whole request body (see below), or `null`. |
| `questions_count` | Only with `questions`. The count of the questions of the request, or `null`. |

The proxy reads `questions` from the whole request body, before the cut of `record_limit`. Thus a long body, for example a body with a large image, drops no question from the record. The proxy reads at most 16 × `record_limit` bytes of the body. This bound is a chosen value, not a measurement: a parse uses many times the memory of the body ([`PARSE_TIMES`](src/nookku/model_api.py)). For a `gzip` or `deflate` body, the proxy decodes at most 16 × `record_limit` + 1 bytes. The body must be a JSON object. Each item of its list `questions` that is an object gives one question: `name`, `type`, `instructions` and `options`. `options` is the list of the `value` of each item of `choices` for a `choice`, the list of the `label` of each item of `levels` for a `score`, and `null` for another type. Each of these values is a string, a number, a boolean or `null` as it came. Another value, for example a list, becomes its JSON text, so the row has no deep value. A JSON object with no list `questions` has 0 questions. `questions_count` is the count of the questions. The list keeps the questions in their order while the list has at most `record_limit` bytes of UTF-8 (the JSON text of each question as the row writes it, with each lone surrogate as its escape text, section 2, and `, ` between questions). After the first question that does not fit, the proxy only counts the remaining questions. Thus the list can have fewer questions than `questions_count`. If the body has more than 16 × `record_limit` bytes, or it is not a JSON object, `questions` and `questions_count` are `null`. The trace then gives a `questions_lost` finding (section 8.6). The proxy forwards the body with no change. The row of an older proxy has no `questions` and no `questions_count`. The row of a refused request (section 7.6) also has no `questions` and no `questions_count`, because the API got no question.

`result` is an object with `model`, `text` (the text blocks joined), `tool_calls` (a list of `id`, `name` and `input`), `stop_reason`, `usage` and `error` (the `message` of the `error` object of the API, or `null`). The result of a `/decisions` call also has `answers`. The proxy reads the result from the decoded response body, as JSON or from the `data` of the SSE events:

- The proxy reads the SSE events with the parser of the tap (section 4.1), so both read a stream with the same rules. It does not change a forwarded byte.
- If the API stopped in the middle of a UTF-8 character, the parser ignores that incomplete character at the end of the body. If other bytes of a stream are not UTF-8, the result has no events and the error `the stream is not UTF-8`.
- An event with the name `error` sets `error`: the `message` of its `error` object, or else its data.
- If the response or its decoded body is longer than `record_limit`, the proxy reads the result from the start that it kept, and `result` also has `cut: true`. For a `gzip` or `deflate` body, the proxy decodes up to `record_limit` bytes of that start. Of an SSE stream, it reads only the events that end before the cut, with a blank line. A JSON body that the cut stops is not JSON, but the cut is the reason. Thus the result then has the `error` `null`, not `the response is not JSON`.
- If the test ends before a response ends (section 7.6), the proxy reads the result from the bytes that came, as for a cut response. Thus `result` has `cut: true`, and `stream` has its value from the `Content-Type`. The row of a harness call keeps no text of these bytes.

The parsers of each model call:

- `anthropic`, path that ends with `/v1/messages`: the `content` blocks, `stop_reason` and `usage`. In a stream: `message_start`, `content_block_start`, `content_block_delta` (`text_delta` and `input_json_delta`), `message_delta` and `error`.
- `openai`, path that ends with `/chat/completions`: `choices[0].message` (`content` and `tool_calls`), `finish_reason` and `usage`. In a stream: the `delta` of choice 0 of each chunk. The `arguments` of a tool call are parsed as JSON. If they are not JSON, `input` is the text.
- `openai`, path that ends with `/responses` (also `/v1/responses`): the Responses API. A path after the response id, for example `GET /responses/<id>`, is not a model call. The parser reads the response object:
  - `text` is the `text` of each `output_text` part of each `message` item in `output`, joined.
  - Each `function_call` item in `output` is a tool call. `id` is its `call_id`, because a later request gives the result with this id. `input` is its `arguments`, parsed as for `/chat/completions`.
  - `stop_reason` is the `status` of the response, for example `completed`, `incomplete` or `failed`. `usage` is `usage`. `error` is the `message` of the `error` object.
  - In a stream, the parser keeps the output items by their `output_index`. `response.output_item.added` and `response.output_item.done` set the item. `response.output_text.delta` adds its `delta` to the text of the part at `content_index`. `response.function_call_arguments.delta` adds its `delta` to the `arguments` of the item. Thus a stream that stops before its end keeps the text and the arguments that came. The parser reads `model`, `status`, `usage` and `error` from the `response` object of `response.created`, `response.in_progress`, `response.completed`, `response.failed` and `response.incomplete`. An `error` event gives `error` from its `message`. The parser does not read the other events.
  - This parser follows the OpenAI API reference of 2026-10-07, the date when it was read: [create a response](https://developers.openai.com/api/reference/resources/responses/methods/create) and [streaming events](https://developers.openai.com/api/reference/resources/responses/streaming-events).
- `openai`, path that ends with `/decisions` (also `/v1/decisions`): the Decisions API (public beta). A path after `/decisions` is not a model call. The parser reads the decision object as JSON. The API reference gives no stream, so the parser also reads a body with `stream: true` as JSON:
  - `model` is `model`, `usage` is `usage` and `error` is the `message` of the `error` object. `text` is `""`, `tool_calls` is empty and `stop_reason` is `null`, because a decision has no status.
  - `answers` holds one object for each item of `answers`, in the same order. Each object has `type`, `name`, `value`, `probabilities` and `confidence`. `value` is `probability` for the type `predicate`, `choice` for `choice` and `score` for `score`. `probabilities` is the list of the answer as the API gives it: `value` and `probability` for a choice, and also `label` for a score. A `predicate` answer has no `probabilities` and no `confidence`. Their value is then `null`.
  - An answer of the type `refusal` has only `type` and `name`. The model did not answer that question. Its `value`, `probabilities` and `confidence` are `null`. A refusal is not an error: the API gives answers to the other questions of the call. An answer of another type keeps `type` and `name`, and its `value` is `null`.
  - This parser follows the OpenAI documents of 2026-10-07, the date when they were read: the [Decisions guide](https://developers.openai.com/api/docs/guides/decisions) and the API reference [create a decision](https://developers.openai.com/api/reference/resources/decisions/methods/create).

To read a new model call, the proxy adds one row to its table of model calls (the API, the end of the path and the format) and one parser for the format. The trace selects its reader of the request by the same format (section 8.4).

### 7.8 Codex hook gate

Codex skips a hook that a person did not trust. Then a relayed prompt goes to the model, and a hook cannot detect this, because it does not run ([proofs/spikes/codex-plugin.json](proofs/spikes/codex-plugin.json)). Thus the gate runs outside the hooks ([`src/nookku/codex_gate.py`](src/nookku/codex_gate.py)):

1. `start` and `mode on` run the gate before relay mode goes on. The gate starts `codex app-server` in the project and reads `hooks/list`. It never changes the trust of a hook. A person does the trust step.
2. The nookku hooks are the hooks of a plugin with an id that starts with `nookku@`, and the project hooks with the command of `nookku init codex`. If Codex lists a nookku hook of the plugin, or `.codex/hooks.json` has a nookku hook, the gate requires the `UserPromptSubmit` and the `PreToolUse` hook of that origin.
3. The gate refuses the test with each reason, and does not change relay mode, if a required hook is:
   - **missing**: Codex does not list it. Codex lists the project hooks only in a project that a person trusts;
   - **disabled**;
   - **not trusted**: its trust status is not `trusted`, for example `untrusted` or `modified`;
   - **modified**: its matcher, its timeout or its command differs from this version of nookku. For a project hook, the command includes the Python of this nookku. For the plugin, the SHA-256 of `nookku-hook.sh` must also be the SHA-256 of this version, because the hook part of the trust hash of Codex does not cover the script ([proofs/codex-gate/gate.json](proofs/codex-gate/gate.json)). Since codex-cli 0.169.0, the trust hash has a second part, which changes with the files of the plugin. An older Codex has no second part. A hook whose key `async` in the answer of `hooks/list` is not `false` is also modified. With `"async": true`, codex-cli 0.169.0 starts the hook and does not wait for it, so the hook cannot block the prompt or the tool call ([`dispatcher.rs`](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/hooks/src/engine/dispatcher.rs), and `can_apply_control_effects` in [`mod.rs`](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/hooks/src/engine/mod.rs)). codex-cli 0.169.0 gives the key for each command hook ([data](proofs/codex-gate/hook-keys.json), [method](scripts/proof_codex_hook_keys.py)). A hook with no such key in the answer passes: the source of the tags `rust-v0.130.0` and `rust-v0.140.0` gives no key, and that Codex does not load an async hook, so the hook is missing. The other keys of a command hook of codex-cli 0.169.0 are `command`, `commandWindows`, `timeout`, `statusMessage` and `additionalContextLimit` ([`hooks.rs`](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/protocol/src/hooks.rs)). None of them stops the wait.
4. The gate also refuses a test if the plugin and the project hooks are both on, because then each message goes to the agent two times. It also refuses a test if a warning or an error of `hooks/list` names nookku. If Codex cannot parse a hooks file, it lists no hook of that file and gives only a warning ([proofs/spikes/codex-plugin.json](proofs/spikes/codex-plugin.json)).
5. The gate cannot read the hooks in these cases:
   - **No `codex` command.** If the command (`NOOKKU_CODEX`, else `codex`) is not on `PATH`, Codex cannot run, and the gate passes with no check.
   - **A relative `CODEX_HOME`.** The gate refuses the test, also if the path exists ([#902](https://github.com/mohanraj00/nookku/issues/902)). Codex reads the path from its own working folder, and gives it to a hook with no change. Thus nookku cannot know which folder Codex uses. An empty value is the same as no value.
   - **`codex app-server` stops before it answers.** If `.codex/hooks.json` of the project has a nookku hook, the gate refuses the test. Else the gate passes, and `start` and `mode on` write a warning with the exit code to stderr, because a person can use nookku with Claude Code alone. The gate cannot see if Codex has the nookku plugin in this case.
   - **No answer in 60 seconds.** The gate refuses the test.
6. `end` runs the gate again. `codex_gate` in `manifest.json` has both results: `codex`, the nookku hooks with their origin, event, trust status, trust hash and script SHA-256, and the problems. If the end result has a problem, or its hooks differ from the start, the end text says that the Codex hooks changed during the test and that the test is not to be trusted. The seal covers the manifest.

The gate does not stop a person who starts Codex with other hooks after the start. The check at the end makes such a change visible in the sealed record.

Claude Code has no list of hooks for a program, so `start` and `mode on` read its settings files ([`src/nookku/claude_gate.py`](src/nookku/claude_gate.py), [#151](https://github.com/mohanraj00/nookku/issues/151)). The files are the user file (`$CLAUDE_CONFIG_DIR/settings.json`, else `~/.claude/settings.json`), `.claude/settings.json` and `.claude/settings.local.json`, with the last file first in precedence. If `enabledPlugins` gives `true` to a plugin with an id that starts with `nookku@`, and a project file has a hook with the command of `nookku init claude-code`, the test is refused and relay mode does not change. `init claude-code` warns if the plugin is on, and `init plugin` warns if the project hooks are on. In a linked git worktree, Claude Code reads the local file of the main checkout, so the check also reads that file. The check does not read managed settings or a `--plugin-dir` of the session. A running session keeps a plugin that it loaded until `/reload-plugins` or a restart, and no program can read that state, so the refusal tells the person to reload.

The same check also refuses a test, and does not change relay mode, in these cases ([#554](https://github.com/mohanraj00/nookku/issues/554)):

- **Project hooks.** A settings file has a hook with the command of `nookku init claude-code`, and the `UserPromptSubmit` or the `PreToolUse` hook is:
  - **missing**: no file has it;
  - **there 2 or more times**: then each message would go to the agent 2 or more times;
  - **modified**: its type is not `command`, or its matcher, its timeout or its command differs from this version of nookku. The command includes the Python of this nookku, and the check compares the path after `--root` after it resolves it. A command with a new line is modified: the shell starts a second command at a new line. A hook with a key other than `type`, `command` and `timeout` is modified: with `"async": true`, Claude Code does not wait for the hook, so the hook cannot block the prompt.
- **All hooks off.** The plugin is on, or a file has a nookku hook, and the file of the highest precedence with a `disableAllHooks` value gives `true`. Then Claude Code runs no nookku hook.
- **Plugin files.** A nookku plugin is on, and `plugins/installed_plugins.json` in the user folder has no install of it with the scope `user` or with the `projectPath` of the project. Or an install folder of the plugin has no `hooks/nookku-hook.sh`, or its `hooks/hooks.json` has no group for the `UserPromptSubmit` or the `PreToolUse` event with the matcher of this version and a `command` hook with only the keys `type`, `command` and `timeout`, whose command is `sh` or `bash`, then `"${CLAUDE_PLUGIN_ROOT}/hooks/nookku-hook.sh"` in double quotes, then the name of the event, with no other word. A space or a tab separates the words. The check refuses other quotes: in single quotes the shell does not expand the variable, and with no quotes a plugin folder with a space splits the path. The check reads what the hooks run, so a plugin from a newer commit with the required hooks passes. The check also compares the hook files of each install with the hash file of that install (below). The `timeout` of the hook must be a whole number of seconds, and at least the timeout of this version: 300 for `UserPromptSubmit` and 30 for `PreToolUse` (`HOOK_EVENTS` in [`src/nookku/kit.py`](src/nookku/kit.py)). A longer timeout passes, so a newer plugin can change it. A hook with a shorter timeout or with no timeout is refused. After a timeout of a `UserPromptSubmit` hook, Claude Code 2.1.319 sends the prompt to the model ([data](proofs/hook-timeout/claude-code.json), [method](scripts/proof_hook_timeout.py)). Thus a hook with a short timeout cannot block the prompt for the time that the relay needs (section 5). The [hooks reference](https://code.claude.com/docs/en/hooks) of Claude Code, read on 2026-11-25, says the same: after a timeout the action goes on, and a `UserPromptSubmit` command hook with no timeout gets 30 seconds.
- **Plugin version.** If the version in `.claude-plugin/plugin.json` of an install is not the version of nookku, `nookku start` prints a warning on stderr and starts the test. The marketplace installs the plugin from `main`, so a version skew between 2 releases is normal.

In a linked git worktree, the check reads each order of the files that Claude Code can read, and refuses if one order has a problem. The check does not read a plugin of `--plugin-dir`.

**Plugin hash file.** The plugin folder has the file `hook-hashes.json` ([#628](https://github.com/mohanraj00/nookku/issues/628)): a JSON object with `v`, `1`, and `files`, the SHA-256 (lowercase hex) of each hook file of the plugin by its path in the plugin folder, with `/`. The hook files are each file in `hooks/` and its subfolders, and `.claude-plugin/plugin.json`, because its key `hooks` names the hooks file of the function hooks. `tests/test_plugin.py` fails if the file in the repo differs from the plugin files, and `scripts/plugin_hashes.py` writes it again. The check reads the hash file of each install, so an install from a newer commit of `main` has the table of its own files. The check refuses a test if the hash file of an install is missing or not valid, or if a hook file of the install has another SHA-256 than the table (`changed`), is not there (`missing`), or is not in the table (`new`). A link to a folder, and an entry that is not a regular file, never agree with the table. Then a person or a tool changed the install after the install. The table does not stop a change of the hook files and of the table together: it shows a change that leaves the table as it is. `.gitattributes` turns off the change of the line ends for `plugins/nookku/`, so a checkout gives the same bytes on each system.

**Sealed refusal record.** If the Claude Code check or the Codex hook gate refuses `start` ([#628](https://github.com/mohanraj00/nookku/issues/628)), no test starts and relay mode does not change. `start` then writes a folder `refused-<YYYYmmdd-HHMMSS>-<8 hex>` in the tests folder (section 7) with one file, `refusal.json`. `mode on` with an entry, `check` and `run` start a test, so their refusals also write a record. `refusal.json` is a JSON object:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | The record version, `1`. |
| `refusal` | string | The id of the record: the name of its folder. |
| `refused` | number | The Unix time of the refusal. |
| `command` | string | `start`. |
| `harness` | string | `claude-code` or `codex`: the check that refused the start. |
| `root` | string | The project root. |
| `problems` | list of strings | Each reason of the refusal, as the text of the refusal gives it. |
| `versions` | object | `nookku`, the version, and `claude-code` and `codex`, the output of `claude --version` and `codex --version`, or `null`. |

Then `start` seals the folder as the bridge seals a test folder (section 7.4): `seal.json` in the folder and the copy in `~/.nookku/seals/<id>.json`. Thus `nookku verify <id>` shows if the record changed. The text of the refusal names the folder of the record and the command `nookku verify <id>`. Before the write, the tests folder goes into `tests-dirs.json` (section 7), so the relay protects the record also in a tests folder outside the state folder. The relay denies each model write to the folder, also to a `report.md` in it (section 5). The folder and `refusal.json` must be new: the write never goes into an existing folder or through a link. If the record cannot be written, the start is still refused, and the text says that nookku cannot write the record.

A record is not a test. A folder of the tests folder whose name starts with `refused-`, in any case, is a refusal record. A test id of the bridge starts with a digit. The readers of the tests folder skip such a folder: the latest test of the state folder, the test of the evaluation (section 9.1), the stopped test of `nookku status` (section 7.2), the chat page, the dashboard and its API, for example `GET /api/v1/runs`. A command that takes a test id, for example `nookku trace` or `nookku transcript`, refuses the id of a record and names `nookku verify <id>`. A gate run (section 7.15) gives the error of a refused test, and that text names the record. The conformance cases in `conformance/refusal/` give the record, its seal check, and the readers that find no test.

**Refusal log.** Each refusal of the Claude Code check and of the Codex hook gate also adds one JSON row to `.nookku/refusals.jsonl`: `ts`, the Unix time, `command`, `start` or `mode on`, `harness`, `claude-code` or `codex`, `nookku`, the version, `problems`, each reason of the refusal, and `record`, the id of the sealed refusal record, or `null` if the refusal wrote no record. The log is for a person: it has no seal. The relay denies a model write to it (section 5). Nookku does not write the row if `.nookku` or the log is a symlink or if the log is not a regular file. If the row cannot be written, the start is still refused.

### 7.9 Policy file

`.nookku/policy.json` holds the keys that control the guard. The model can change `config.json` for normal app work, so a check of single keys in a shell edit of `config.json` is not reliable. Thus these keys are in a separate file that the model never writes ([`src/nookku/policy.py`](src/nookku/policy.py)).

- The file is a JSON object. If it does not exist, each key has its default, and each default is the strict value. If the file is not a JSON object, or has a key or a value that is not known, `start` and `check` stop with the error and exit with 1.
- `nookku policy` prints each key with its value. `nookku policy set <key> <value>` writes one key. Only a person runs it, in a shell. The relay denies it from the model (section 5).
- `manifest.json` records the value of each key as `policy`. `config_sha256` records the SHA-256 of the file, as for each configuration file in `.nookku/`.
- The plugin has no options, so no plugin option can change a policy key.
- Each guard rule that a person can change adds its key to this section, with its default and its conformance cases. The keys:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `guard_fields` | list of strings | `["path", "file_path", "url", "uri", "command"]` | The fields of a tool input that the guard reads, for a tool that is not a shell or a file tool (section 5). `nookku policy set guard_fields path,url` takes the names separated by commas. |
| `guard_reads` | list of strings | `[]` | More programs that the read check accepts (section 5), with each argument. Thus a program that can write a file or start a program with an argument, for example `fd --exec`, weakens the guard. `nookku policy set guard_reads` prints a warning about this. A program of the built-in list keeps its own check. The deny of the policy file does not use this key. `nookku policy set guard_reads od,hexdump` takes names separated by commas. A name has only letters, digits, `.`, `_`, `+` and `-`, and does not start with `.`, `+` or `-`. Thus a shell expansion such as `$X` or a glob such as `r?` is not valid, because the shell can change it into another program. An empty value clears the list. |
| `scripts` | `person` or `model` | `person` | Who runs `nookku run --script`. With `person`, the relay denies `nookku run` from the model (section 5). |
| `control_distance` | whole number, 0 or more | `2` | The edit distance at which the hook refuses a message near a control prompt, in relay mode and with relay mode off (section 5). The value 0 turns off the rule. `nookku policy set control_distance 1` takes the number. |
| `answer_keys` | list of strings | `[]` | The answer keys that a model tool call may not name (section 5, "Answer keys"): 0 to 100 paths in the project. A path names a file, or a folder with each file in it. It is relative to the project folder, with `/` between its parts. It has no empty part and no part `.` or `..`, and its first part is not the state folder. It has no white space, no control character and none of the characters ``" ' ` ; | & < > ( ) , { } * ? [ ] \ : ~ $ = # !``, because the relay reads the words of a command. `nookku policy set answer_keys keys/stock.json,keys/more` takes paths separated by commas. It removes a `./` at the start and a `/` at the end of a path. An empty value clears the list. The limit of 100 is a chosen value. |

The conformance cases of the deny are in [`conformance/policy/`](conformance/policy/). Each case is a hook event, the files of the project, and the decision of the relay.

### 7.10 Scripted tests

`nookku run --script <file> [--entry <name>]` runs a scripted test. Each message comes byte for byte from a script file that exists before the test starts. The model never retypes a message: it gives only the path of the script and the name of an entry.

A script has one of 2 forms. Each text message is the decoded JSON string. Each structured input has its own canonical JSON text (section 6).

- JSONL: one row for each turn, each a JSON object with `said` (a string or a structured input object, section 6). A row can also have the number `during` (below), and no other key. A last empty line is permitted.
- JSON: one array of strings. The first character that is not white space is `[`.

The script must be UTF-8 and must have at least one message. A message with a lone surrogate (section 2) is refused. `run` reads the script before the test starts, and a script that breaks a rule starts no test.

`--entry` takes only a name from `entries` (section 7.1), not a command line, because an entry from the model can be any program, and then the test proves nothing. An unknown name starts no test. Without `--entry`, the test uses `entry`.

`run` then:

1. Starts a test (section 7.2). It copies the bytes of the script into the test folder as `script.jsonl` or `script.json`, before the bridge starts, so the seal covers the copy. The manifest records `entry_name` and `script`. `run` does not switch relay mode on, so a typed prompt never becomes a turn of a scripted test.
2. Sends each message to the entry and waits for its reply. For each message, it writes a relay row with `"harness": "script"`. If a turn has no reply, it sends no more messages. A row with `during` is a second message: `run` sends it before the reply of the message before it (below).
3. Ends the test. The bridge gives the audit the script copy, so the audit also runs the script check (section 3.2, step 7).
4. Prints the test id, the count of turns, the exit code of the audit, the trace summary and the verdict (section 7.14), and with `--evaluate` the evaluation prompt (section 9.2). It does not print the replies: the evaluation reads the records. Without `--evaluate` or `--no-evaluate`, the `evaluate` key decides.

`run` exits with 0 if the audit is clean, and with 1 if the test did not start, a turn has no reply, the audit is not clean or the Codex hooks changed (section 7.8). With `--verdict`, `run` also exits with 1 if the verdict is not `pass` (section 7.14).

The policy key `scripts` (section 7.9) decides who runs a scripted test. With `person`, the default, the relay denies `nookku run` from the model (section 5), and the MCP tool `run_script` of `nookku mcp` refuses to run. With `model`, the model can run a scripted test with `nookku run` or with `run_script`, which takes `path` and `entry`. The `path` must name a file in the project folder after symlinks resolve, else `run_script` refuses. If the policy file is not valid, `run_script` refuses.

The transcript shows a scripted turn as `script, turn N`, never as a typed turn.

**Second message.** A user can send a second message while the agent still works on the first one. A row of a JSONL script with the key `during` tests this:

```json
{"said": "Refund order 5120."}
{"said": "Stop. Do not refund it.", "during": 0.5}
```

- `during` is a number of seconds from 0 to 60. The limit of 60 is a chosen value. `run` sends the message that many seconds after it sent the message before it, and it does not wait for the reply of that message. It sends the message with the header of a second message and the request `id` of the message before it. The tap gives it to the entry at once after the entry got that message, also for `during: 0` (section 4.2). The message came during the turn only if the tap started to write it to the entry before the tap got the reply line of that turn. The time when the tap wrote the row of that turn does not count.
- The first row cannot have `during`, and the row before a row with `during` cannot have it. Thus a second message always comes during the turn of a message that waited for its reply. A JSON array script has no second message. A script that breaks a rule starts no test.
- `run` waits for the 2 replies. Then it writes the 2 relay rows in the order of the script. If one of the 2 turns has no reply, it sends no more messages.
- The agent contract says what the entry can do with a second message (section 6). The trace records what it did (sections 8.3 and 8.6): the times of the 2 turns, which reply came first, and each call that started before the second message and has no result.
- **Fail closed.** If the tap got the reply of the message before it before the tap started to write the second message, the entry did not get it during a turn. The tap record shows this (section 8.3). `run` then fails with exit code 1 and the problem `Message <n> of the script has `during`, but the entry did not get it during turn <n-1>: the reply of turn <n-1> came first. Make the turn slower or the number smaller.` The test stays in the tests folder.
- `nookku script save` writes no `during` key, so a script that it saves sends each message after the reply before it.

**The owner of a test.** The process that runs a scripted test is the owner of the test: `nookku run`, or `nookku gate run` in the default mode. The bridge of the test runs in its own session, so a signal to the owner does not go to the bridge. The owner gives the bridge a pipe as its stdin and writes nothing to it. When the owner ends for any reason, also with SIGKILL, the system closes the pipe. The bridge then ends the test as for `end` (section 7.2): it stops the entry and its process group, writes the records and seals the test folder. The bridge starts this watch before it starts the entry. Thus the time limit of a program that calls Nookku does not leave the entry in operation. There are 3 limits. A child of the entry with its own session or its own process group is not in the group (section 4.2). If the bridge also gets SIGKILL, nothing stops the entry until `nookku end`. A test that `nookku start` starts has no owner, because it must continue after that command.

**Simulated user.** `nookku run --persona <file> [--entry <name>]` runs a test in which a simulated user writes each message (#520). The harness model plays the user in a new session. It gets only the persona, the goal and the turns so far, not the app spec, the records or the findings. Nookku calls no model: it runs the runner of the config key `persona_runner` (section 7.1), `claude-code` if the config has no such key (#667). `--persona` and `--script` cannot be given together.

- The persona file is a JSON object with only the keys `persona` and `goal`, 2 strings that are not empty or only white space, and `turns`, an integer from 1 to 50, the turn limit. The limit of 50 is a chosen value. It can also have the key `proofs` ("Proofs of a simulated user" below). The file must be UTF-8, and a string with a lone surrogate (section 2) is refused. `run` reads the file before the test starts, and a file that breaks a rule starts no test.
- `run` starts a test as in step 1 above. It copies the bytes of the persona file into the test folder as `persona.json`, before the bridge starts, so the seal covers the copy. The manifest records `persona` (section 7.2), and `script` is `null`.
- For each turn, the runner `claude-code` starts `claude -p` in a new temporary folder, with `--setting-sources ""`, `--tools ""`, `--strict-mcp-config`, `--disable-slash-commands`, `--no-session-persistence` and a fixed system prompt. The session thus loads no settings, no `CLAUDE.md`, no plugin, no hook and no MCP server, has no tool and keeps no session file. The session gets no variable whose name starts with `NOOKKU_`, and no `CLAUDECODE` or `CLAUDE_CODE_ENTRYPOINT`. It gets `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` (section 5), and an empty `CLAUDE_CODE_PLUGIN_DIRS`, so no mod of the tester loads. The prompt on stdin has the persona, the goal, and each earlier message and its `shown` reply. The session has 300 seconds, a chosen value.
- A declared command starts in a new empty temporary folder and gets the prompt of `claude-code` on stdin. A relative path in the command thus points into that folder, not into the project. The message is its stdout. Nookku cannot check what a declared command loads, so the tester owns its isolation. The prompt holds each earlier reply of the agent, and an agent under test can be hostile. Thus a command with a tool that reads files or the network can send a secret to the agent in its next message. A declared command must have no tools.
- Each runner gets the environment of `claude-code`, with no variable whose name starts with `NOOKKU_`, and has 300 seconds. The cases are in [`conformance/persona_runner/`](conformance/persona_runner/).
- The message is the stdout of the session as UTF-8, with the white space at the start and at the end removed. If the message is `GOAL MET`, the simulated user ends the test. Else `run` sends the message to the entry byte for byte, and writes a relay row with `"harness": "simulated-user"`.
- The run stops when the simulated user writes `GOAL MET` (`goal`), after `turns` messages (`limit`), at a turn with no reply (`no_reply`), or if the session exits with a code that is not 0, takes too long, or gives a message that is empty, not UTF-8 or with a lone surrogate (`error`). Before it ends the test, `run` writes `simulated_user.json` into the test folder, so the seal covers it: `harness` (`claude-code` or `command`), `command` (the declared command, or `null`), `version` (the first word of the output of `claude --version`, or `null`; always `null` for a declared command), `turns`, `limit`, `ended` and `error` (the cause, or `null`). A `simulated_user.json` of Nookku 0.6.2 or older has no `command`, and its `harness` is `claude-code`.
- `run` exits with 1 if the run ended with `no_reply` or `error`, if no message was sent, or for a cause of the exit codes above. A run that ends with `goal` or `limit` and a clean audit exits with 0.
- The audit has no script check, because the test has no script. The transcript shows a turn of the simulated user as `simulated user, turn N`. The chat page sends nothing during the test, as for a scripted test.
- The messages are not deterministic, so a gate run never starts a simulated user (section 7.15), with any runner. To test the agent again with the same messages, save the test with `nookku script save` and run the script ([ADR 0002](docs/contributing/adr/0002-seeded-faults-personas-answer-keys-verifiers.md#decision-2-persona-sets-547-and-the-simulated-user-520)).

**Proofs of a simulated user.** `GOAL MET` is the opinion of a model. A persona file can have `proofs`, a list of 1 to 20 exact checks of the calls in `backend.jsonl` (section 7.6), with no model (#847). The test then has 2 separate values: `goal_claimed` from the simulated user and `goal_proved` from the record. A proof changes no verdict and no exit code. The prompt of the simulated user never has a proof.

Each proof is an object with these keys. Another key is refused. 20 proofs and 1000 calls are chosen values.

| Key | Type | Meaning |
|---|---|---|
| `name` | string | The name of the outcome: 1 to 64 characters of `a-z`, `0-9` and `_`. Each name is unique in the file. |
| `backend` | string | The name of a backend of the egress answer (section 7.11). If the test has no such backend, `run` sends no message, and the run ends with `error`. |
| `method` | string | The method, in the letters `A` to `Z`. |
| `path` | string | The path. It starts with `/` and has no query. The match is exact, and a proof does not check the query. |
| `status` | integer | The HTTP status, from 100 to 599. |
| `request`, `response` | object | Optional. Fields of the JSON body: a dot path and its value, which is a string, a number, `true`, `false` or `null`. Each part of the path is a key of an object. A missing key is not `null`, and a number is not equal to its text. |
| `count` | integer | Optional. The number of complete matches, from 1 to 1000. The default is 1. |

A call is a complete match if its `backend`, `method`, `path`, `status` and each declared field are the same. The bridge computes each outcome after the proxies stop and before the seal:

| `result` | When | `reason` |
|---|---|---|
| `proved` | The number of complete matches is `count`. A stop of the run does not change this. | `null` |
| `unproved` | There are more matches than `count`, also after a technical stop. | `too_many_matches` |
| `inconclusive` | The record does not have all of a body that the proof reads, and that call can change the result: the body is cut, it is not UTF-8 text, or the stream of the response stopped. | `body_not_readable` |
| `inconclusive` | There are fewer matches than `count`, and the run had a technical stop. | The `stop_reason` |
| `unproved` | There are fewer matches than `count`, and the run had no technical stop. | `no_match` or `too_few_matches` |

`simulated_user.json` then has these keys too. With no `proofs`, it has none of them:

- `goal_claimed`: `true` if the simulated user wrote `GOAL MET`.
- `goal_proved`: `false` if an outcome is `unproved`. Else `null` if an outcome is `inconclusive`. Else `true`.
- `stop` and `stop_reason`: how the run ended. The list is closed, and the first row that applies counts:

| `stop` | `stop_reason` | Cause |
|---|---|---|
| `technical` | `record_not_complete` | The bridge did not end the test, or `backend.jsonl`, `trace.jsonl`, `findings.json` or the tap record is missing or not valid. The tap record is also not complete if a turn with a reply has no row. A test with no backend call has no `backend.jsonl`, and a run in which the tap got no message has no tap record. These 2 are no cause. |
| `technical` | `runner_error` | The run ended with `error`. |
| `technical` | `transport_fault` | The run ended with `no_reply`, and the last turn has no row in the tap record. |
| `technical` | `outside_failure` | A row of `outside_failures` (section 8.13) has more `calls` than `retried`. |
| `entry_failure` | `unparsed` | The tap record has an `unparsed` row. |
| `entry_failure` | `no_reply` | The run ended with `no_reply`, for example because the entry exited or took too long. |
| `normal` | `null` | Each other run. |

- `outcomes`: one object for each proof, in the order of the file: `name`, `result`, `matches` (the number of complete matches), `turn` and `reason`. `turn` is the turn of the last match of a proved outcome, from the trace (section 8.1), or `null` if the call was between 2 turns.

An entry failure is a fail of the app, so an outcome with no match stays `unproved`. A technical stop is not a fail of the app. The output of `run` has one line for the goal and one line for each proof. If the bridge cannot compute the outcomes, `bridge.log` has the error, and the output says so. A gate run refuses a persona file with `proofs` (section 7.15), because it starts no simulated user and has no result for a proof. The hand-written cases are in [`conformance/persona_proof/`](conformance/persona_proof/).

**Save a test as a script.** `nookku script save [TEST]` writes a script from a test, so the tester can send the same messages again after a fix. The "Save as script" button of the chat page (section 5) does the same for the test that the page shows.

- The script is JSONL: one `{"said": "..."}` row for each `turn` row of the relay record, in file order. Each `said` is the text of the turn, byte for byte, or the structured input object that its version 0.6 relay row names. The saved script gives the same input type and bytes on read. Each control character in a message, also a line feed, is a JSON escape, so each row is one line. Each other character stays as it is, also U+2028. `run` reads the script with no change.
- The path is `.nookku/scripts/<test id>.jsonl`. The form of a script has no other field, so the file name records the source test id. When `run` runs the script, the manifest of the new test records this path in `script.source`.
- The guard protects `scripts/` as a state file (section 5), so a model tool call cannot change a saved script before the tester runs it. A model command can read it. The relay also denies a model command that runs `nookku script`, with each policy (section 5, "Drive commands").
- The command prints the `run` command. In the project folder, the script path is relative. In another folder, the command has `--root` and the full script path, because `run` reads a relative script path from the current folder. With the policy key `scripts` set to `model`, a model call that runs `nookku run` or `run_script` with this path is denied too, because the guard cannot tell a run from a write.
- The command reads the relay record with the reader of section 2, so a `said` with a lone surrogate gives an error. It writes no script if the record is not valid or has no turn. Before it writes, it reads the script again with the reader of `run`, and writes nothing if a message is not the same.
- The page server takes the button request with the checks of each page `POST` (section 5). The body is a JSON object with the text `test`. The test id must name a folder in the tests folder (section 7), else the page shows the error and nothing is written.

**Replay.** `nookku replay <script> [--base TEST]` runs the script with the steps of `run` above, then compares the new test with the old test. The old test is `--base`, else the test whose id is the name of the script file, as `nookku script save` names it. If `--base` names no test folder, `replay` runs nothing and exits with 2. If no old test is found, `replay` runs the script and prints that it has no test to compare with.

- The diff pairs turn n of the old test with turn n of the new test. A turn that only one test has is a changed turn.
- The reply of a turn is the tap `reply` (section 2.1), not the relay `shown`, because the tap records what the agent sent. The turns pair with the tap exchanges as in step 1 of the audit (section 3.2). A turn with no paired exchange, or with a null reply, has no reply.
- A turn changed if the reply is not the same, byte for byte. The word diff splits each reply into words and runs of white space. Before the compare, it removes the equal words at the start and at the end. It compares the part that is left with the shortest edit script of Myers (1986). In a run of changes, the deleted words come before the inserted words. A run of only white space between 2 changes goes into the change, in the deleted and in the inserted part. One diff of 2 tests has a budget of [5,000,000](src/nookku/replay.py#L28-L33) steps for all of its turns. A step is one compare of 2 words or one diagonal of the algorithm. If a turn needs more steps than are left, the diff marks all of its changed part as deleted and inserted, with no compare. Each later turn of that diff gets the same result. This budget is a design value, not a measurement: it keeps the time of a diff short ([the test](tests/test_replay.py#L112)). The equal and deleted parts give the old reply, and the equal and inserted parts give the new reply.
- `replay` adds to the lines of `run`: the count of changed turns, each changed reply with `[-deleted words-]` and `{+inserted words+}`, the test of a changed turn that has no reply, and the 2 test ids to select on the dashboard. With `--json`, the result also has `diff`, with the data of `api/diff` (section 5, "Diff page"), or null. A changed reply does not change the exit code: it is the exit code of `run`.
- If a record of either test is not valid, the diff has no turns and an error.

**Recorded backends.** `nookku replay <script> --recorded [--base TEST] [--verdict]` replays the script with the responses of the base test, so a changed reply comes from the agent and not from a live backend (#523). `--recorded` needs a base test: without `--base` and with no test of the script name, `replay` runs nothing and exits with 2.

- `replay` refuses to start if the seal of the base test is not intact with a `same` copy (section 7.4), because then the replay cannot trust the base records. It also refuses if the egress answer has a stdio MCP server with an `env`, or a database with an `env` and `record: proxy`, because the replay has no player for these parts (#621). A refusal starts no test.
- The bridge copies `relay.jsonl`, `tap.jsonl`, `backend.jsonl`, `model_api.jsonl` and `mcp.jsonl` of the base test, if they exist, into the folder `base/` of the new test, before the proxies start. The bridge reads each file once and does not follow a symlink. Each file must have the SHA-256 of the seal copy outside the test folder, a file that the copy names must exist, and a file that it does not name must not exist. Else `replay` starts no test. The bridge copies only the bytes of that read. The bridge reads the egress answer of the replay from one read of `manifest.json` of the base test, with the same rules. Thus a manifest that changes after the seal check cannot remove a player. The seal of the new test covers the copies. The manifest key `replay` is an object with `base`, the base test id, `files`, the SHA-256 of each copied file, and `ignore`, the value of the config key `replay_ignore` at the start (section 7.1). A test that is not a recorded replay has `"replay": null`. A manifest of Nookku 0.6.2 or older has no `ignore`, and that means no rules.
- Each HTTP proxy of the test (sections 7.6, 7.7 and 7.12) is then a player. A player sends no request to its backend. It reads the request and writes its row as a live proxy does, and gives the app a response of the base record of the same proxy: the same `backend`, `api` or `server` name. A row with no `request_body` object, or with the error `the request stream stopped: <reason>`, is not a recorded call.
- Each player makes a new random token when the test starts (`secrets.token_urlsafe(32)`). The variable of the app gets the URL of the proxy with `/<token>` as the first part of its path, before the path of an MCP URL. The proxy removes this part before the match and the row, so the row has the path of a live proxy. A request whose path does not start with the token gets status 403 with `{"error": "nookku player: the request path has no token of this test"}`, and no 100 Continue. The proxy writes no row for it and does not read its body. Thus another local process that finds the port of a player does not get the recorded responses. A recorded `Location` header that starts with one `/` goes to the app with `/<token>` before it, so that the app follows the redirect through the player. The row keeps the recorded value. The manifest and the log of the bridge give the URL with no token. An app that builds its URLs from the host of the variable and drops its path gets 403 in a recorded replay.
- A request matches the first unused recorded call with the same `method`, `path`, `query` and `request_body.sha256`. The query is the query of the row, with the values of secret parameters removed (section 7.6), so a new key does not break the match.
- **Match rules.** The `ignore` of the manifest key `replay` gives the rules of each proxy with that name. With no rule for the proxy, the match is exact, as above. A rule changes only the compare of the query or the body:
  - `query`: the match splits each query at `&`. It removes each part whose name, the text before the first `=`, is in `query`. Then it compares the parts that are left, in their order, as text. An absent query (`null` in the row) is an empty query here, so `/stock` matches `/stock?ts=200` if `ts` is in `query`.
  - `body`: if the 2 request bodies have `text` and `cut` `false`, and each `text` is JSON, the match removes the value at each path of `body` from the 2 JSON values. Then it compares the 2 values as JSON text with sorted keys and no white space. A part of a path that is a number selects that index of a list. A path to a key of an object removes the key, and a path to an item of a list sets it to `null`, so the other indexes do not change. A path with no value changes nothing. If a body is not such a JSON text, the match compares `request_body.sha256`.
  - The order of the keys of a JSON object and the white space of a body with a `body` rule thus do not change the match. With no `body` rule, the match compares the SHA-256. The order of the recorded calls is the order of `started`, then the order of the lines. Each recorded call answers one request at most.
- A matched call gives its `status`, its `response_headers` and its body, byte for byte. A body with `decoded` goes to the app decoded, with no `Content-Encoding` header. A call with the error `the stream stopped: <reason>` gives its bytes and then stops with the same reason. A call with the error `the backend did not answer: <reason>` gives status 502 and the same error again.
- A request has no recorded response (a miss) if no call matches, or if the matched call cannot be given again: its body has `cut` `true` (`the recorded response is cut at record_limit`), its body has `omitted` (`the record of a harness call keeps no body`, section 7.7), its error is `the test ended before the backend answered` or `the test ended before the stream ended` (`the base test ended before this call ended`), its text or base64 does not have its `sha256` (`the recorded body does not have its SHA-256`), a response header has the value `<removed>` (`a recorded response header has a removed secret value`), or it is a response with no body and the row has no `response_length` (`the record has no length of a response with no body`). The player cannot give the true value of a removed header, and a placeholder would change the input of the app. A row of Nookku 0.5.9 or older has no `response_length`. With no match, the reason is `the base test has no unused call with this method, path, query and body`. On a miss, the app gets status 502, and the row has the error `the backend did not answer: the replay has no recorded response: <reason>`.
- Each row of a player has the field `replay`: an object with `line`, the line of the matched call in the copy of the base record (from 1), or `null`, `miss`, the text `the replay has no recorded response: <reason>`, or `null`, and `ignored`, the sorted list of the rules that the match of this request used. A rule is in the list if the request and the matched call do not have the same value for it: `body:<path>` if the value at the path is not the same JSON text or only one body has it, and `query:<name>` if the parts with the name are not the same. The list is `[]` for an exact match and for a miss. A row of Nookku 0.6.2 or older has no `ignored`.
- `replay` prints one line for each row of a player with an `ignored` that is not empty: `Match rule: <file>: <name>: <method> <path>: the match ignored <rules>.`, with the rules joined by `, `. With `--json`, the result has `ignored`: a list with `file`, `name`, `method`, `path`, `line` (the line of the row) and `ignored` for each such row.
- The trace gives the findings `replay_changed` and `replay_miss` (section 8.6). In a recorded replay, the default limit of each of these classes is 0 (section 7.14), so a changed reply or a miss fails the verdict. A row of the app spec for the class replaces its default limit. If the app spec has compared records (section 7.23), the bridge also copies `trace.jsonl` of the base test into `base/`, with the same rules, and the trace also gives the findings of that section. With `--verdict`, `replay` exits with 1 if the verdict is not `pass`, as `run --verdict` does.

A proof replayed the toy shop script 10 times after its 2 toy services stopped, and 10 of 10 replays had no diff in the findings ([data](proofs/replay/results.json), [method](scripts/proof_replay.py)). The case [`conformance/replay/match.json`](conformance/replay/match.json) gives recorded calls, requests and the expected outcome of each request: the order of `started`, one use of each call, a second proxy, a body that does not match, a cut body, a stopped stream, a backend that did not answer, 2 calls open at the end and a refused request. The case [`conformance/replay/match_rules.json`](conformance/replay/match_rules.json) gives match rules: a body with a new `request_id` that matches with a rule and misses with no rule, a query parameter, a nested path and a path in a list, a key on one side only, another key order, a body that is not JSON, and a rule of another proxy.

### 7.11 Egress discovery

The agent changes during development, so a config of its services gets old. The harness reads the code of the agent and knows its services and their authentication. Thus each test starts with an egress answer of the harness model ([`src/nookku/discovery.py`](src/nookku/discovery.py)). The answer names each egress part of the agent: each service that the agent calls. Nookku keeps no config of the egress between tests.

**The flow.**

1. The tester types the prompt `nookku start`. If no test runs, the config can start a test, and no fresh answer exists, the relay starts no test and does not change relay mode. It lets the prompt go to the model with this context: the text `nookku: no test started yet. The model now finds the egress of the agent, and shows you each part. Check the parts. Then type nookku start again to start the test with them.` and the discovery task [`src/nookku/discover.md`](src/nookku/discover.md), with the project root.
2. The model reads the code, writes the answer as JSON to `.nookku/egress.json` with its file tool, and runs `nookku register --file .nookku/egress.json`. After a valid answer, `register` removes this file, and the start also removes it, so an old file never gives the next answer. The task does not use a heredoc, because the Bash check of Claude Code can refuse a heredoc that holds JSON. A person can also give the answer on standard input. `register` checks the answer with the rule below. If the answer breaks the rule, `register` writes nothing, prints the error and exits with 1. Else it writes `.nookku/discovery.json`, prints one line for each part, and exits with 0. With `--json`, it prints `registered` and `parts`, or `error`.
3. The model shows the lines to the tester. If a part is wrong, the tester tells the model, and the model runs `register` again. The developer configured the harness and the agent, so the tester usually accepts the first answer. This is the same for a new project and for Codex.
4. The tester types `nookku start` again. The start takes the fresh answer (section 7.2). The start text names each part, as `register` does. When `current.json` of the new test exists, the start removes `.nookku/discovery.json`. Thus the next test needs a new answer.

A fresh answer is the answer of `.nookku/discovery.json` with a `registered` time of 30 minutes or less before the start ([`FRESH`](src/nookku/discovery.py)). This value is a design value, not a measurement: the code of the agent can change after the answer. A start checks the answer of the file again with the rule below, because a tool call of the model can write the file. An answer that is not fresh or that breaks the rule is not an answer.

`nookku start` in a shell, `nookku mode start`, `nookku check` and `nookku run` use the fresh answer in the same way, but `nookku check` does not remove it. Thus the tester can run `nookku check` and then start the test with the same answer. A person can run `nookku register` in a shell first. With no fresh answer, each of them starts no test, exits with 1, and gives the text `no test started: nookku has no egress answer from the last 30 minutes. Type the prompt nookku start in the harness, so that the model finds the egress of the agent. Or run nookku register with the answer (SPEC.md section 7.11).` `nookku replay` uses the answer in the manifest of the old test, so a replay has the egress of its source test. If the old test has no valid answer, the replay uses the fresh answer.

`.nookku/discovery.json` is a JSON object: `v` (`1`), `registered` (the Unix time) and `answer`. The guard protects it as a state file during a test (section 5). The manifest records the answer of each test under the seal (section 7.2), before the entry starts.

**The answer.** The answer is a JSON object with exactly the 5 lists `model_apis`, `backends`, `mcp_servers`, `databases` and `other`. A list can be empty. Each part is an object with exactly the keys of its list. Each key is required, and only the values of the table can be `null`:

| List | Keys | Proxy |
|---|---|---|
| `model_apis` | `api`: `anthropic` or `openai`. `env`: the variable of its base URL. `url`: the upstream URL, or `null` (section 7.7). | yes (section 7.7) |
| `backends` | `name`, `env`, `url`: the upstream URL (section 7.6). | yes (section 7.6) |
| `mcp_servers` | `name`. `transport`: `stdio` or `http`. `env`: the variable that holds the command or the URL, or `null`. `command`: a list of words for `stdio`, else `null`. `url`: the URL for `http`, else `null`. | yes if `env` is not `null` (section 7.12) |
| `databases` | `name`. `kind`: for example `postgres` or `sqlite`. `env`: the variable of its address, or `null`. `address`: `host:port/database`, a file, or `null`. `record`: `proxy` or `driver` (see "The driver trace"). | yes if `record` is `proxy` (section 7.13) |
| `other` | `name`, `kind`, `detail`: for example a queue or a mail service. `record`: `driver` or `none` (see "The client trace"). | no |

The rule of the answer:

- Each text has a character that is not white space and no lone surrogate (section 2).
- Each `env` is a variable name of letters, digits and `_`, and does not start with a digit. It is not a variable that the bridge gives the entry: `NOOKKU_TEST_DIR`, `NOOKKU_TEST_ID` or a variable of section 7.5. Each `env` that is not `null` occurs one time in the answer.
- Each part has its own name. The name of a model API is its `api`. So one API occurs one time.
- The `record` of an other part is `driver` or `none`.
- The `record` of a database is `proxy` or `driver`. Only a database with the `kind` `postgres` and an `env` that is not `null` can have `proxy`.
- If a database with `record: proxy` has the same system as a database with `record: driver` (section 8.6), the `address` of the driver database is `host:port` or `host:port/database`. An IPv6 host is in `[ ]`. The coverage check needs this address to tell the calls of the 2 databases apart.
- Each `url` is an `http` or `https` URL with a host, and with a valid port or no port.
- The answer holds the names of the variables, never their values. A `url` with a user or a password is refused. A `url` with a value of a secret query parameter (the rule of section 7.6) is refused. An `address` with `@` is refused. An `address` with a value of a secret key (the rule of section 7.6) in a `key=value` word is refused, for example `shop?password=x` or `host=db password=x`. A word ends at a space, `;`, `&` or `?`. A `url` that the URL parser cannot read, for example `http://[`, is refused as a `url` that is not an http or https URL. A stdio `command` with a value of a secret key (the rule of section 7.6) is refused: a `key=value` or `--key=value` word with a value, or a word `--key` or `-key` with a next word. The check also reads the shell words of each word with a space, for example the program of `sh -c`. The value goes in a variable of the server.

The error texts are in [`src/nookku/discovery.py`](src/nookku/discovery.py). The conformance cases in `conformance/discovery/` give an answer and the lines and the unseen parts of the start text, or the error.

**The proxies.** The bridge starts one proxy for each part with a proxy in the table, before it starts the entry. If a proxy cannot start, the bridge does not start the entry, and the start stops. Thus the entry never starts with a direct path to a part that has a proxy. A part with no proxy does not stop the test. The start text then says that the report recommends a way to see its calls, for example logs or OpenTelemetry spans, and the manifest names the part in `unseen`.

**The driver trace.** The Postgres proxy is the first choice for a database. It is outside the app process, and it records the rows of each answer. The driver trace is the second path: the OpenTelemetry spans of the database driver in the app process. The answer gives `record: driver` for a database that is not Postgres, and for a Postgres database whose proxy cannot connect. An example is an app that does not read a `postgres://` URL from a variable. For a database with `record: driver`, the discovery task tells the model to add the OpenTelemetry instrumentation of the driver to the agent, with the statement text on. Examples are the instrumentations of psycopg, asyncpg, SQLAlchemy and node-postgres. The SDK of the app sends the spans to the OTLP receiver of the test through the variables of section 7.5. Thus a driver trace needs the receiver: an answer with `record: driver` and the config key `otel: false` stops the start with an error that names the database. The bridge starts no proxy for the database, and the manifest names it in `driver`, not in `unseen`. The trace makes a database call from each span (section 8.4). A driver trace has no rows, and an instrumentation can hide parameter values, so the report says so (section 9.3).

**The client trace.** An other part has no proxy. If an OpenTelemetry instrumentation exists for its client, the answer gives `record: driver`, and the spans of the client in the app process record its calls. Examples are the instrumentations of kafka-python, confluent-kafka, aiokafka, pika, aio-pika, celery and boto3sqs in Python, and of amqplib and kafkajs in Node. The `kind` of the part is the `messaging.system` value of its spans, for example `kafka`, `rabbitmq` or `aws_sqs`. A Redis store or queue is a database with the kind `redis` and `record: driver`, because its spans are database spans. A vendor SDK that sends HTTP calls is a backend if a variable gives its base URL, so the backend proxy records it. Else it is an other part with the kind `http`, and the instrumentation of the HTTP client, for example of httpx, requests or urllib3, gives a span for each call. For a part with `record: driver`, the discovery task tells the model to add the instrumentation to the agent before the answer is registered. The client trace needs the OTLP receiver, as the driver trace does: an answer with `record: driver` and `otel: false` stops the start with an error that names the part. The manifest names the part in `client_trace`. A span records the call, for example the topic, the queue, the operation and the status, but not each byte of the message. A proxy records each byte. The answer gives `record: none` for a part with no standard instrumentation, for example a mail service that the app calls with smtplib. The test does not record the calls of such a part, and the manifest names it in `unseen`.

**The start text.** The start text has the line `Egress of the agent:` and one line for each part, in the order of the table: `- <kind> <name>: <target> (proxy)`, `(driver trace)` for a database or an other part with `record: driver`, or `(no proxy)`. The kind is `model API`, `backend`, `MCP server`, `database` or `other`. The target is `<env> -> <url>` for a model API and a backend, with `the URL in <env> or the default` for a `null` URL. For an MCP server, it is the transport, then `<env> -> ` if `env` is not `null`, then the command words or the URL. For a database, it is the kind and the variable, else the address. For another part, it is the kind and the detail. An answer with no part gives the line `- no egress part: the agent calls no service`. If a part has a driver trace, the start text then has the line `The OpenTelemetry spans of its driver record each database with a driver trace. A driver trace has no rows and can hide parameter values.` If an other part has `record: driver`, the start text has the line `The OpenTelemetry spans of its client record each other part with a driver trace. A span records the call (topic, queue, operation and status), but not each byte of the message. A proxy records each byte.` If an other part has `record: none`, the start text has the line `The test does not record the calls of these other parts: <names>.`, with the names in the order of the answer, joined with `, `.

**The coverage check.** After the test, the trace compares the OpenTelemetry spans and logs of the app with the proxies of the test (the check `unseen_call`, section 8.6). Each call that went to an address of no proxy gives a finding. The check does not read `app.log`, because its text has no fixed form. The evaluation reads the findings and the `unseen` parts, and the report recommends a way to see the calls of each part with no proxy (section 9.3).

### 7.12 MCP proxies

An app can call an MCP server for its tools ([`src/nookku/mcp_proxy.py`](src/nookku/mcp_proxy.py)). The bridge can change how the app finds a server only through a variable. Thus an MCP server of the egress answer (section 7.11) has a proxy only if its `env` is not `null`. A server with no variable is in `unseen`.

**HTTP.** For each `http` server with a variable, the bridge runs one proxy on `127.0.0.1` at a free port, before it starts the entry. It gives the entry the URL of the proxy in the variable `env`, with the path and the query of the `url` of the server, for example `http://127.0.0.1:41002/mcp` for `https://tickets.toy.test/mcp`. The proxy has the rules of a buffered backend proxy (section 7.6), with 5 changes. With `body_limit: "stream"`, it uses the default numeric limit:

- It sends the path and the query of each request of the app to the server with no change. It adds no base path, so the server gets its own endpoint.
- It sends each part of the response to the app when the part comes, with the rules of the model API proxy (section 7.7), because an MCP server can answer with an event stream.
- It keeps only the first 1 MiB of a response, because an event stream can have no end. If the response is longer, `response_body` has `size` and `sha256` of all the bytes that went to the app, `cut` `true`, and the first 1 MiB as they came, with no decoding.
- A stream of a server, for example a `GET` stream of events, can stay open until the end of the test. When the proxy stops, the row of a stream that is still open has the `status`, the `response_headers` and the `response_body` of the bytes that came, and the `error` `the test ended before the stream ended`.
- Its rows go to `mcp.jsonl`, with `server` (the `name` of the server) in place of `backend`, and with `transport` `"http"`. In `WWW-Authenticate` response headers, the record keeps only Bearer challenges, their `scope` and the error codes `invalid_request`, `invalid_token` and `insufficient_scope`. It replaces a header with no Bearer challenge with `<removed>`. It forwards the original headers.

**stdio.** For each `stdio` server with a variable, the bridge gives the entry a command line in the variable `env`. Each word is quoted for a POSIX shell. The app splits the line into words and starts it in place of the server. The command comes from the answer that the tester accepted, and the start text shows each word of it (section 7.11). The wrapper starts `command` with no shell and copies each byte between the app and the server with no change. The recorder writes each complete line of a chunk to `mcp.jsonl` before the wrapper copies the chunk. Thus a complete request line has its row before its response. The last bytes with no `\n` are one line when their direction ends. The wrapper exits with the exit code of the server, or with 127 if the server cannot start. It sends SIGTERM and SIGINT to the server when it gets them.

In normal mode the line starts `mcp-stdio --folder <test folder> --name <name> -- <command>` with the Python and library folder of the bridge, in isolated mode. The wrapper writes the record. If it cannot write a row, it keeps copying the bytes.

In untrusted mode the wrapper and server run as the entry account. The wrapper uses the runner's Python in isolated mode and only its standard library. It needs no Nookku install or credential in its environment. The bridge listens on a random Linux abstract Unix socket for each server. The bridge gets the server name from the listener. It accepts a connection only if Linux `SO_PEERCRED` gives the entry UID.

The wrapper uses a connection for each direction. A frame starts with a direction byte, then a four-byte unsigned length in network byte order, then that many bytes of data. The direction byte is [0 for `to_server` and 1 for `from_server`](src/nookku/mcp_stdio_client.py). The direction is fixed on a connection. Length zero ends that direction. The bridge sends [answer byte `0x01`](src/nookku/mcp_stdio_client.py) after it writes all complete lines of the frame, or the last line at the end of the direction. The wrapper copies only data that gets an answer. The two directions can read, wait for answers and write independently. If a connection fails or no answer comes within the [wrapper limit](src/nookku/mcp_stdio_client.py), the wrapper stops the server, exits with a nonzero code and writes only `nookku mcp-stdio: recording failed.` for this error.

The [stdio limits](src/nookku/mcp_stdio_client.py) are 64 KiB per chunk, and the [bridge limits](src/nookku/mcp_stdio_gate.py) are 32 open connections and 10,000 rows per test. The bridge accepts at most 64 MiB of data and writes at most 64 MiB of stdio rows per test. The recorder holds at most the first 1 MiB of a line and keeps its size and hash as the bytes come. A longer line can pass with a cut body and the full size and hash. A refused UID writes no row and does not fail the test. An invalid frame, a chunk above the limit or a connection from the entry UID above the limit writes no row for that input and fails the test. A row or byte limit, a write error, a blocked answer or a drain timeout also fails the test. The bridge closes a failed connection without an answer for the failed frame. The reason names the server and the failure or limit. It contains no data from a frame. A client that does not read an answer can pass only if the socket accepts the answer and the connection ends without another error. The bridge cannot know whether the client read an answer that the socket accepted.

From the time when the bridge starts to stop the entry, a connection that ends in a frame or before its answer does not fail the test. The stop can cut a frame, and the wrapper copies no byte without its answer. The bridge drops the incomplete frame. Before that time, such a connection fails the test. If the recorder itself stops before the end, the test also fails.

After the runner proves the stop, the bridge closes the listeners and drains the open connections in the [drain limit](src/nookku/mcp_stdio_gate.py). At the end of a connection it writes the last line. Then it builds the trace and seals the record. If the stop is not proven, the bridge closes the listeners and connections without a drain. The stop failure still follows section 7.15.

A stdio row has these fields:

| Field | Meaning |
|---|---|
| `v`, `type` | `1`, `"message"` |
| `server`, `transport` | The `name` of the server, and `"stdio"`. |
| `ts` | The Unix time of the row. |
| `direction` | `to_server` (from the app) or `from_server` (from the server). |
| `body` | The line with its `\n`, as a body of a `backend.jsonl` row (section 7.6). The recorder keeps only the first 1 MiB of a line, and it counts `size` and `sha256` of all the line as the bytes come. |

Each stdio row uses one write to a file opened with `O_APPEND`. In untrusted mode the bridge sets `server`, `transport` and `ts`. At the end of the test, the bridge stops the HTTP proxies after it stops the entry, as in section 7.6. Then it writes the empty file `.mcp-closed` in the test folder. A normal wrapper writes no row after this file exists. A stdio server has no network address, so its value in `proxies` of the manifest is `stdio`. Recorded replay still refuses a stdio server with a variable (section 7.10).

### 7.13 Postgres proxies

An app can call a Postgres database ([`src/nookku/db_proxy.py`](src/nookku/db_proxy.py)). A database of the egress answer (section 7.11) has a proxy only if its `record` is `proxy`. The answer rule lets `proxy` only for the `kind` `postgres` with an `env` that is not `null`. A database with `record: driver` has no proxy: the driver trace records its calls (section 7.11). Each error of this section that stops the start ends with the text `If the proxy cannot connect to this database, give 'record' driver for it in the egress answer, and add the OpenTelemetry instrumentation of its driver to the agent.` Thus the model can give the driver trace in place of the proxy. The case `test_a_proxy_error_at_the_start_names_the_driver_trace` in [tests/test_discovery.py](tests/test_discovery.py) checks it.

**The variable.** The proxy takes the address of the database from the value of `env` that the bridge has, because the value can hold the user and the password, and the answer never holds them. The value must be a `postgres://` or `postgresql://` URL with a host. A value with no host, a port that is not valid, a query parameter `host`, `hostaddr`, `port` or `service`, also with an empty value (libpq would connect to that address, past the proxy), an `sslmode` that is not `disable`, `allow`, `prefer`, `require`, `verify-ca` or `verify-full`, or a `gssencmode` of `require` stops the start of the test with an error that names the variable. A variable with no value also stops the start. The port is 5432 if the URL has no port. The proxy reads the query as libpq does: only `%XX` changes, and a `+` stays a `+`.

**The TLS settings.** The proxy takes each TLS setting from the URL, else from the variable of libpq in the environment of the bridge, which the entry also gets: `sslmode` (`PGSSLMODE`), `sslrootcert` (`PGSSLROOTCERT`), `sslcrl` (`PGSSLCRL`), `sslcrldir` (`PGSSLCRLDIR`), `ssl_min_protocol_version` (`PGSSLMINPROTOCOLVERSION`) and `ssl_max_protocol_version` (`PGSSLMAXPROTOCOLVERSION`). The URL wins over the variable, as in libpq.

- The `sslmode` is `prefer` if the URL and `PGSSLMODE` give none, as in libpq. With `sslrootcert=system`, it is `verify-full`, as in libpq 16 and later. `sslrootcert=system` with another `sslmode` stops the start, because libpq refuses this pair.
- The root certificates are the file in `sslrootcert`, the trusted roots of the system for `sslrootcert=system`, or else `~/.postgresql/root.crt` if it exists, as in libpq. A `verify-ca` or `verify-full` with no root certificates stops the start.
- The revocation lists are the file in `sslcrl` and the folder in `sslcrldir`, or else `~/.postgresql/root.crl` if it exists. The proxy uses them only with a file of root certificates, as libpq does: not for `sslrootcert=system`, and not with no root certificates. It then checks each certificate of the chain against the lists.
- The minimum TLS version is `ssl_min_protocol_version`, or `TLSv1.2`, the default of libpq. The maximum is `ssl_max_protocol_version`, or none. A value that is not `TLSv1`, `TLSv1.1`, `TLSv1.2` or `TLSv1.3` stops the start. A minimum above the maximum also stops the start.
- A file or a folder that does not exist stops the start. A relative path also stops the start, because libpq reads it from the working folder of the app, which can be a different folder.
- `requiressl` (`PGREQUIRESSL`) and `sslcertmode=require` (`PGSSLCERTMODE`) stop the start, because the proxy cannot do them. Give `sslmode` in place of `requiressl`.
- `PGSSLROOTCERT=system` or `PGSSLNEGOTIATION=direct` in the environment stops the start. libpq also reads them for the plain connection of the app to the proxy, and refuses them with `sslmode=disable`. Give the value in the URL.
- `PGHOSTADDR` or `PGSERVICE` with a value, or `PGGSSENCMODE=require`, in the environment stops the start, as the query parameters `hostaddr`, `service` and `gssencmode=require` do. With them, libpq would connect the app past the proxy. libpq ignores an empty `PGHOSTADDR` or `PGSERVICE`, and so does the proxy.

**The URL of the app.** The bridge gives the entry the same URL in `env`, with the host and the port of the proxy (`127.0.0.1` and a free port), with no TLS parameter of libpq (each parameter that starts with `ssl`, and `requiressl`), and with `sslmode=disable` at the end of the query. The app speaks plain text to the proxy, only on `127.0.0.1`. The user, the password, the database and the other query parameters of the URL do not change, byte for byte. Nookku never writes the value into a record, the manifest or a log. `proxies` of the manifest holds `postgresql://127.0.0.1:<port>`, and `sslmode` of the manifest holds the `sslmode` of the proxy to the database, by the name of the database. The cases are in [`conformance/database/`](conformance/database/).

**The copy.** The proxy speaks the Postgres protocol 3.0 over TCP to the app and to the database. It copies each byte of each direction with no change, with one exception at the start of a connection. To an `SSLRequest` or a `GSSENCRequest` of the app, the proxy answers `N` (no encryption) itself, and does not send the request to the database. The app then sends its startup packet. Thus the proxy can read each message, and it speaks no TLS to the app. To the database, the proxy does what the `sslmode` of the URL of the app tells libpq to do. The proxy connects to the database before it reads a byte of the app. A connection over the cap of section 7.6 gets a Postgres `ErrorResponse` with SQLSTATE `53300`. The proxy opens no connection to the database. It writes a `connect` row with the error `no connection: the proxy has too many open connections (at most <count>)`, `parameters` `null` and an empty `declined` list.

- For `disable`, the proxy sends no `SSLRequest`.
- For `allow` or `prefer` (the default), it sends an `SSLRequest`. If the database answers `S`, the connection uses TLS, with no check of the certificate, as libpq does for `prefer`. If the database answers `N`, the connection stays plain.
- For `require`, `verify-ca` or `verify-full`, it sends an `SSLRequest`, and the connection must use TLS. If the database answers `N`, the connection stops. The proxy never falls back to plain text.
- `require` checks no certificate. If the proxy has root certificates (see "The variable"), `require` checks the chain as `verify-ca` does, as libpq does.
- `verify-ca` checks that the certificate of the database has a chain to a root certificate.
- `verify-full` also checks that the certificate has the host of the URL.

If a check fails, the connection stops. Thus the connection to the database is never less safe than the connection of the app with no proxy. If the connection to the database stops at the start, or the database does not answer, the proxy writes a `connect` row with an `error` that starts with `no connection:`, and closes the connection to the app. No byte of the app goes to the database. The proxy writes the row of each message of each direction before it sends the message. Thus the row of a request comes before the row of its response. The recording never stops the copy: if a row cannot be written, the proxy copies the bytes and writes no row.

The proxy writes these rows to `database.jsonl`. Each row has `v` (`1`), `type`, `database` (the `name` of the database), `connection` (the number of the connection, from 1, for each proxy) and `ts` (the Unix time of the row):

| `type` | More fields |
|---|---|
| `connect` | `parameters`: the parameters of the startup packet, for example `user` and `database`, or `null`. The value of a parameter with a secret name (the rule of section 7.6) is `<removed>`. In `options`, the value of each `-c name=value` or `--name=value` setting with a secret name is `<removed>`. The proxy still sends the startup packet with no change. `declined`: `ssl` or `gss` for each request that the proxy answered with `N`. `error`: `no connection: <reason>` if the database did not answer, `no startup` if the app sent no valid startup packet, else `null`. |
| `cancel` | None. The app sent a `CancelRequest`. The proxy sends it to the database and closes the connection. |
| `message` | `direction`: `to_server` or `from_server`. `tag`: the type byte of the message. `size`: the length field of the message. `fields`: the fields below, or `null`. |

The `fields` of a message:

| Direction and tag | `fields` |
|---|---|
| `to_server` `Q` (query) | `query` |
| `to_server` `P` (parse) | `statement`, `query` |
| `to_server` `B` (bind) | `portal`, `statement`, `parameters`: each value as text, `null` for NULL, or `{"base64": ...}` for a binary value or bytes that are not UTF-8. `results`: the result format codes (`0` text, `1` binary) |
| `to_server` `E` (execute) | `portal` |
| `from_server` `T` (row description) | `columns`: the column names |
| `from_server` `D` (data row) | `values`: each value as text if its bytes are UTF-8, `null` for NULL, else `{"base64": ...}`. The proxy does not know the format of a column, so the text of a binary value gives its bytes again as UTF-8. |
| `from_server` `C` (command complete) | `command`, for example `SELECT 1` |
| `from_server` `E` (error), `N` (notice) | `severity`, `code`, `message` and `detail`, if the message has them |
| `from_server` `Z` (ready for query) | `status` |
| `from_server` `R` (authentication) | `auth`: the authentication type, with no other byte |

Each other message, and a message longer than 1 MiB, has `fields` `null`. The proxy copies the bytes of a message longer than 1 MiB when they come, and it does not keep them. A `to_server` `p` message (a password or a SASL message) always has `fields` `null`, so the record never holds a password. The query texts and the values are not secret to the record, as the bodies of a backend call (section 7.6).

At the end of the test, the bridge stops the proxies after it stops the entry. A proxy then writes no row and closes each open connection. Thus each row is in `database.jsonl` before the trace and the seal.

### 7.14 Verdict

The verdict gives one result for a test: `pass` or `fail`. A program, for example a CI job, reads it with no model. It compares the count of each finding class of `findings.json` (section 8.6) with the limits of the app spec.

**The limits.** The limits are the rows of the `Verdict` section of the app spec files (section 7.1, key `spec`). The section and its table follow the rules of the `Trace points` section (section 8.6): a heading of any level with the text `Verdict`, in any case, and the first table after it. The header row must have the columns `Finding` and `Most`, in any order, and can have more columns. The reader removes each backtick and the white space at the start and the end of a cell.

- `Finding` is the name of a check of section 8.6, for example `agent_error`, or of an issue class of section 9.3, for example `tone`. A row of an issue class is the opt-in for the issue rows of that class (section 9.4).
- `Most` is the most findings of that class that the test can have: a whole number from 0 to 999999999, with 1 to 9 digits.

A class with no row has no limit. A part of a section that the reader cannot take is a problem: a section with no table, a table with no rows, a row with a different count of cells, a row with no `Finding`, a `Finding` that is not a check of section 8.6 or an issue class of section 9.3, a second row for one class, or a `Most` that is not a whole number of this form. A problem fails the verdict, because the tester wanted a limit that the verdict cannot use.

If the manifest has the key `answer_key` (section 7.17) and `findings.json` has an `answer_key_missing` finding with the `detail` `the answer key cannot be used: <reason>`, the problem is `the answer key cannot be used: <reason>`. Thus a test that declares a key fails if the check cannot use the key, for example if the bridge cannot write `answer_key.json`, with any limits. In the same way, a `citation_out_of_scope` finding with the `detail` `the citation scope cannot be used: <reason>` gives the problem `the citation scope cannot be used: <reason>` (section 8.6), and a `retrieval_miss` finding with the `detail` `the retrieval cannot be used: <reason>` gives the problem `the retrieval cannot be used: <reason>` (section 7.17).

At the start, the bridge reads the limits and writes them into the manifest, as the key `verdict`: `limits`, an object with the limit of each class, and `unread`, a list with the `file`, the `line` and the `problem` of each problem, 200 at most (section 8.6, `trace_points_unread`). The seal covers the manifest, so a change of the limits after the start breaks the seal. In a recorded replay (section 7.10), `limits` also has the limit 0 for `replay_changed` and for `replay_miss`, unless the app spec has a row for the class. If the app spec has compared records (section 7.23), the same rule applies to `replay_record_changed` and `replay_record_no_data`. A later change of the app spec does not change the verdict of a test. A manifest with no key `verdict`, from Nookku 0.5.6 or earlier, has no limits.

The toy shop allows 0 `agent_error` and at most 1 `repeated_reply` ([APP_SPEC.md](examples/toy-shop-full/APP_SPEC.md)):

```markdown
## Verdict

| Finding | Most |
|---|---|
| `agent_error` | 0 |
| `repeated_reply` | 1 |
```

**The end of the entry.** Some agents exit with a code that is not 0 after the end of their stdin, so a failure at the end (`entry_failed`, section 8.6) fails no verdict by default. A row `entry_failed` with the limit 0, in the app spec or in the `limits` of a gate file, is the opt-in. If the manifest does not have a valid `entry_exit` object (section 7.2), the `count` of the class is `null` and never 0. Thus a test with the limit fails with an exit code that Nookku does not know, for example in untrusted entry mode, and a gate limit or a total limit of the class fails too (section 7.15). A test with no limit of the class does not change its verdict. The cases are `entry_failed_limit`, `entry_failed_no_limit`, `entry_exit_limit_pass` and `entry_exit_unknown_limit` in [`conformance/verdict/`](conformance/verdict/), and `entry_failed_limit` and `entry_exit_limit_pass` in [`conformance/gate/`](conformance/gate/).

**`verdict.json`.** Step 5 of section 7.2 writes `verdict.json` after `performance.json`, and `nookku trace` writes it again (section 7.4). The seal covers it. It is one JSON object:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `test` | string | The test id from the manifest, else the name of the test folder. |
| `verdict` | string | `pass` if each class has `verdict` `pass` and `problems` is empty. Else `fail`. |
| `limits` | object | The limit of each class that has one: first the checks, in the order of section 8.6, then the issue classes, in the order of section 9.3. |
| `classes` | list | One object for each check of section 8.6, in the order of the table: `check`, `count`, `most` and `verdict`. |
| `problems` | list of strings | Each problem, in this order: the manifest, the limits, `findings.json`, the answer key, the adjudications and the issue rows. |
| `adjudications` | object | Only for a test folder with `adjudications.jsonl` (section 7.17). `mismatches`: the `count` of `answer_key_mismatch`. `open`: the mismatches with no adjudication. `agent_wrong`, `key_wrong` and `both_acceptable`: the mismatches with that current outcome. `counted`: `open` plus `agent_wrong`, the count after the adjudications. `mismatches`, `open` and `counted` are `null` if `findings.json` has no valid count for the class. With a problem of the adjudications, each mismatch is open. |
| `citation_evidence` | object | Only for a test whose manifest has `citation_evidence` `app` in `trace` (section 8.6, "Citation evidence"). `app_only`: the count of the rows of `citations` in `findings.json` with the `evidence` `app`. These are the locators that only a tool span of the app resolved. `app_only` is `null` if `findings.json` has no valid `citations` list. |
| `issues` | list | Only if a limit names an issue class. One object for each issue class with a limit, in the order of section 9.3: `class`, `model` and `human` (the count of the rows of each author type in `evaluation.json`), `count` (`model` plus `human`), `most` and `verdict`. `model`, `human` and `count` are `null` if `evaluation.json` has a problem. `verdict` is `pass` if `count` is not `null` and is `most` or less. |

Version 1 is frozen. A later version only adds optional fields, and keeps each field of version 1 with its type and its meaning. [`conformance/compat/verdict_v1.json`](conformance/compat/verdict_v1.json) pins the fields ([compatibility.md](docs/reference/compatibility.md#verdictjson-version-1-is-frozen)).

In `classes`:

- `count` is the count of the class in `counts` of `findings.json`, or `null` if `findings.json` has no valid count for the class. For `entry_failed`, `count` is also `null` if the manifest does not tell how the entry ended (above).
- `most` is the limit of the class, or `null` if it has no limit.
- `verdict` is `pass` if `most` is `null`, or if `count` is not `null` and is `most` or less. Else it is `fail`. Thus a class with a limit and no valid count fails.
- For the class `answer_key_mismatch` of a test with the key `adjudications`, `verdict` compares `counted` of `adjudications` with `most`, not `count`. `count` stays the count before the adjudications.

The problems:

| Problem | Text |
|---|---|
| The manifest is not a valid JSON object. | The error of the reader of the manifest. |
| A part of a `Verdict` section is not a limit. | `<file> line <line>: <problem>`, for each record of `unread`. |
| The key `verdict` of the manifest does not have the form above. | `The key verdict of manifest.json is not valid.` The verdict then uses no limits. |
| The bridge detected a stdio MCP recording error (section 7.12). | The reason in `mcp_stdio_error` of the manifest. The case is [`mcp_stdio_error`](conformance/verdict/mcp_stdio_error/). |
| `findings.json` does not exist. | `findings.json is missing.` |
| `findings.json` is not JSON. | `findings.json is not valid JSON.` |
| `findings.json` has no object `counts`. | `findings.json has no counts object.` |
| The manifest has `citation_evidence` `app`, and `findings.json` has no list `citations` whose rows each have an `evidence` of `record`, `app` or `null`. | `findings.json has no valid citations list.` |
| `adjudications.jsonl` breaks a rule of section 7.17. | The text of that section. |
| `adjudications.jsonl` is not a file that the verdict can read, for example a symlink or a folder. | `adjudications.jsonl is not a file that the verdict can read.` |
| A limit names an issue class, and the test folder has no `evaluation.json`. | `evaluation.json is missing.` |
| A limit names an issue class, and `evaluation.json` breaks a rule of section 9.4. | The text of that section, for example `evaluation.json issue 2: its class is not an issue class of SPEC.md section 9.3.` |
| A limit names an issue class, and `evaluation.json` is not a file that the verdict can read. | `evaluation.json is not a file that the verdict can read.` |

**Issue classes.** The verdict reads `evaluation.json` only if a limit names an issue class. Each row counts, of each author type. With no limit of an issue class, no issue row fails a verdict, and the verdict is the same with and without `evaluation.json` (CONSTITUTION.md, "Verdicts"). At the end of a test, no `evaluation.json` exists, so a limit of an issue class fails the verdict until a person runs `nookku evaluation import`.

A test with no limits passes when its `findings.json` is valid and it has no problems.

**Output.** `nookku run` and `nookku trace` print one line with the verdict and the reason of each `fail` of a class and each problem. They print it if the verdict has a limit, if the verdict is not `pass`, if it has the key `adjudications`, or with `--verdict`. Thus a test with no limits and no adjudications that passes gives the output of Nookku 0.5.6. For a test with the key `adjudications`, the line ends with the counts, for example `Adjudications: 3 answer_key_mismatch before, 1 after (0 open, 1 agent_wrong, 1 key_wrong, 1 both_acceptable).` The reason of a `fail` of `answer_key_mismatch` then gives `counted`. For a test with the key `citation_evidence` and an `app_only` of 1 or more, the line has the count before the adjudications, for example `Citation evidence: 3 locators have only app evidence.`, or `1 locator has only app evidence.` Thus a reader of a `pass` sees that the verdict used a statement of the app.

**The verdict of an exit code.** Another user can write the tests folder (section 7), for example on shared storage. That user can replace `verdict.json` after the bridge writes or seals it. Thus a process that gives an exit code from the verdict does not trust `verdict.json` as it is. It uses the verdict only if each of these is true, else the verdict is not `pass`:

1. The seal of the test folder is intact, and the copy of the seal outside the folder is `same` (section 7.4). A seal with no copy (`copy` `none`) is not sufficient, because `seal.json` is in the folder.
2. The process reads `manifest.json`, `findings.json` and `verdict.json` one time each. The SHA-256 of each one is the SHA-256 in the copy of the seal. If the copy of the seal covers `adjudications.jsonl` (section 7.17) or `evaluation.json` (section 9.4), the same is true for that file.
3. The verdict that the process computes again from these bytes of `manifest.json` and `findings.json`, and of `adjudications.jsonl` and `evaluation.json` if the copy of the seal covers them, is the same as `verdict.json`.

`nookku run --verdict` applies this rule after the end of the test, and `nookku trace --verdict` after the rebuild and the update of the seal. The output gives the reason if a check fails. With `--verdict`, set `NOOKKU_HOME` to a folder that the process can write, so that the bridge can write the copy of the seal.

**Exit codes.** By default, the verdict does not change an exit code. The option `--verdict` of `nookku run` and of `nookku trace` makes a verdict that is not `pass` an exit code that is not 0:

| Command | Code | Meaning |
|---|---|---|
| `nookku run --verdict` | 0 | The audit is clean, and the verdict is `pass`. |
| | 1 | The run fails for a reason of section 7.10, or the verdict is `fail`, or the verdict breaks the rule above. A `FAIL:` line names the verdict. |
| `nookku trace --verdict` | 0 | The trace was rebuilt, and the verdict is `pass`. |
| | 1 | The trace was rebuilt, and the verdict is `fail`, or the command could not write `verdict.json`, or the verdict breaks the rule above. |
| | 2 | The trace was not rebuilt (section 7.4). |

The cases in [`conformance/verdict/`](conformance/verdict/) give the spec files, the counts of `findings.json` and the expected `verdict.json`: a `pass` and a `fail` of the toy shop, rows that are not limits, a section with no table, 2 files, no section, no `findings.json`, and a manifest with no key `verdict`. The cases with a name that starts with `issues_` give the issue classes (section 9.4).

### 7.15 Gate run

A gate run is one declared set of scripted tests (section 7.10), with optional proof files. One command runs the set and writes one sealed result. The result holds the verdict of each test, the result of each proof file, one aggregate verdict and a subject digest from the caller. A program, for example a CI job or a rollout controller, reads it with no model. The checks of a gate run are deterministic: each one reads only records that a seal covers.

**The gate file.** The gate file is UTF-8 JSON: an object with the keys `v` and `tests`, and the optional keys `proofs`, `groups`, `totals`, `cases`, `variants`, `entry_trust` and `access`. Another key is refused. A key that occurs 2 times in one object is refused.

| Key | Type | Meaning |
|---|---|---|
| `v` | integer | The gate file version, `1`. |
| `tests` | list | 1 to 200 tests, in the order of the run. |
| `proofs` | list | Optional. 0 to 200 proof files (below, #572). |
| `groups` | object | Optional. 0 to 200 groups of tests (below, #757). |
| `totals` | list | Optional. 0 to 200 total limits (below, #757). |
| `cases` | object | Optional. The list of required cases (below, #857). |
| `variants` | list | Optional. 1 to 200 fault variants (below, #859). |
| `entry_trust` | string | Optional. The only value is `untrusted`. The run requires `--entry-account` or `--entry-pod`. |
| `access` | list | Optional. 1 to 50 access groups (section 7.22, #831). |

Each test is an object with these keys. A key that is not in this table is refused, so an older Nookku does not ignore a check that a later version adds.

| Key | Type | Meaning |
|---|---|---|
| `name` | string | The name of the test. It has the form of a test id (section 7) and is unique in the file, also when case is ignored. |
| `script` | string | The script file (section 7.10). |
| `entry` | string | Optional. The name of an entry in `entries` (section 7.1). Without it, the test uses `entry`. |
| `limits` | object | Optional. The most findings of a class: each key is a check of section 8.6, and each value is a whole number from 0 to 999999999. |
| `persona` | string | Optional. A persona file, with the form of section 7.10 and no key `proofs`. |
| `replay` | object | Optional. A replay check: an object with the keys `base` (the test id of the old test) and `changed` (the most changed turns, a whole number from 0 to 999999999), and the optional key `recorded` (`true` or `false`, #758). Another key is refused. With `"recorded": true`, the test is a recorded test (below). |
| `answers` | object | Optional. The answer key of the test (below, #806): an object with the keys `file` and `match`, and the optional keys `field` and `tolerance`. Another key is refused. |

- A path is relative to the folder of the gate file. An absolute path is refused.
- A gate limit is added to the limits of the app spec (section 7.14). It does not replace them.
- Each check of section 8.6 is deterministic. A model issue class, for example `tone` (section 9.3), is not a check of section 8.6, so a gate limit for it is refused. Thus no model judgment changes the verdict of a gate run of version 1.
- A test has no key `answer_key`. A test with no key `answers` uses the answer key of the app spec: the section `Answer key` declares it (section 7.17). A test with the key `answers` uses its own key (below). The check of the trace compares each answer with no model. A gate limit of `answer_key_mismatch` gives the most mismatches, for example `"limits": {"answer_key_mismatch": 0}`. A key that the check cannot use fails the verdict with any limits.
- Nookku 0.6.2 and older accepted the key `answer_key` and always failed the test with the check `answer_key`. Now the gate file is refused with the text `test <n> has the key answer_key, which this version does not know. Declare the answer key in the Answer key section of the app spec (SPEC.md section 7.17).` Thus `nookku gate run` runs no test and exits with 2. For a gate folder of an older version with the key, `nookku gate verify` cannot use the result and exits with 2. Its output is `gate.json is not valid: ` and then this text.
- `persona` is a record only. A scripted test sends the messages of its script. A gate run never starts a simulated user (section 7.10), because its messages are not deterministic.
- A persona set is a gate file with one test for each persona (#547, [ADR 0002](docs/contributing/adr/0002-seeded-faults-personas-answer-keys-verifiers.md)). The `name` of the test names the persona, and the persona file gives its profile: the persona and the goal. The result gives the verdict and the checks of each test, so it shows each persona. A test with `replay` compares a persona with its test of an earlier run. The tester makes the script of a persona with a simulated user and `nookku script save`, and the gate run sends the script again.
- A replay check compares the new test with its base test, with the rule of `nookku replay` (section 7.10): the replies of the tap records, turn n with turn n, byte for byte. It uses no model. The base test is a test folder in the tests folder of the run. It does not run again.

**The answer key of a test.** A test can name its own answer key with the key `answers` (#806). Thus one project with one app spec can have many keys, for example one key for each group of cases. The object has these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `file` | string | The path of the key file (section 7.17, "The key file"). It is relative to the folder of the gate file. After symlinks resolve, it must be a file in the project and not in the state folder, as a path of the config key `spec` (section 7.1). |
| `match` | string | `exact` or `number`, in lowercase. |
| `tolerance` | string | A string with the form of the `Tolerance` cell (section 7.17), for example `"0.5"`. `number` needs it, and `exact` must not have it. |
| `field` | string | Optional. The dot path of the value in the JSON of the reply, as the `Field` cell (section 7.17). Each part of the path has at least 1 character. Without it, the value is the full reply text. |

`match`, `tolerance` and `field` are the rule of the key, as the `Answer key` row of the app spec gives it. An answer of the key file can have its own rule or `fields` (section 7.17), with no change. The toy shop has one app spec and 2 key files, and each test names its key:

```json
{"v": 1, "tests": [
 {"name": "stock", "script": "scripts/stock.jsonl",
  "answers": {"file": "keys/stock.json", "field": "count", "match": "number", "tolerance": "0.5"}},
 {"name": "refusals", "script": "scripts/refusals.jsonl",
  "answers": {"file": "keys/refusals.json", "field": "outcome", "match": "exact"}}]}
```

- A test with `answers` uses only that key. The check of the trace reads no question of the key of the app spec for this test, so a question of another key gives no `answer_key_missing` finding. A test with no `answers` uses the key of the app spec, or no key if the app spec declares none. Thus the key changes nothing in the ledger and the result of a gate file with no key `answers`.
- The start of a test still reads each app spec file. If the `Answer key` section of the app spec or its key file is not valid, no test of the project starts, also a test with `answers`.
- Before the run makes the gate folder, it reads each key file one time and checks it with the rules of the key file (section 7.17). It also reads the policy file (section 7.9). If a key file cannot be read, breaks a rule or has no protection of the policy key `answer_keys`, the run refuses the gate file: it runs no test, writes no folder and exits with 2. The error starts with `test <n>: `, where `<n>` is the number of the test in the gate file, from 1. A key file has the protection if a path of the policy key is the path of the file in the project, or a folder above it, with the rule of the guard (section 5, "Answer keys").
- The app spec key with no protection gives only a line of the start text (section 7.17). A program reads a gate result, and no person reads a start text there. Thus the key of a test with no protection is a refusal. One path of the policy key can name a folder of key files, so a suite with many keys needs 1 path.
- The run copies the bytes of each key into `inputs/<name>/answers.json`, with the rules of each other copy of `inputs/` (step 3 of "Run"). The row of the test in `run.json` has `answer_key`: the object that the manifest of the test must have (below). The run makes it from the bytes of the copy before the first test starts.
- At the start of the test, the bridge gets the copy and the object from the run. It reads the bytes of the copy, and checks their SHA-256 and the rules of the key file again. If a check fails, the test does not start. The bridge then uses this key in place of the key of the app spec. The manifest key `answer_key` (section 7.17) has `file` (the path of the key file in the project after symlinks resolve, with `/` between its parts), `sha256`, `source`, `version`, `field` (an empty string for a test with no `field`), `match` and `tolerance` (`null` for `exact`). After the entry stops, the bridge writes the bytes of the copy as `answer_key.json` in the test folder. The seal of the test covers the manifest and `answer_key.json`, as for the key of the app spec.
- The result of the test has the check `answers` (below). It comes after the check `entry`, or after `entry_trust` in an untrusted run, and before `verdict`. If it fails, the test gives no count for a total limit, as for each check before `verdict`. `nookku gate verify` computes the check again from the sealed files, so a change of `inputs/<name>/answers.json`, of the manifest or of `answer_key.json` after the run makes the result unusable. The verify reads the copies and not the key file of the project, so a later change of that file changes nothing. Thus the check does not compare `file` with the path of the gate file. `file` names the key file for a person, for the policy check and for a finding record (section 10), and `sha256` pins the bytes of the key.
- A gate limit and a total limit of `answer_key_mismatch` or `answer_key_missing` apply to the test as before. The row of `answers` in `findings.json`, the adjudications and the finding record (section 10) do not change, and a finding record names the key file in `expected.key_file`.
- In the untrusted entry mode, the key file of a test and each path of the policy key `answer_keys` are private paths, and the gates folder with the copy `inputs/<name>/answers.json` is a private path (below). Thus the entry account cannot read the key of a test. In the default mode, the copy is in the gate folder from before the first test, and an entry that can read the project folder can read the key file and the copy (section 7.17, "The seal").
- The gate file version stays `1`, and the version of the result stays `1`. Nookku 1.2.0 and older refuse a test with a key that they do not know. Thus an older Nookku runs no test of a gate file with the key `answers`, and exits with 2. It does not run the test with the key of the app spec. The result gets only a new value of `check`, which version 1 permits (below).

**Untrusted entry mode.** On Linux, `nookku gate run FILE --subject S --entry-account NAME` runs the entry under a dedicated account. See [ADR 0003](docs/contributing/adr/0003-untrusted-gate-mode.md). Without the option, the run uses its normal permissions. A gate file that requires the mode exits with 2 if the run has no option `--entry-account` and no option `--entry-pod`.

- Before it makes a gate folder, the run locks and checks the entry account. It refuses on macOS, or if an account, job, sudo, runtime or access check fails. It exits with 2 and starts no test.
- Each test has a new scratch folder. The entry works in the project folder. The bridge starts tested code through the second-account runner. The entry starts its own stdio MCP servers. For each server with a variable, the bridge records the wrapper's frames as in section 7.12.
- At the end of the test, the runner stops the account and proves the stop with the rule of ADR 0003. The bridge then closes the tap, collects the scratch records, and seals the test. If the stop is not proven or the copy fails, it copies no entry file, fails the test and starts no later test.
- The manifest records `"entry_trust": {"mode": "untrusted", "runner": "account"}`, `entry_stopped` (true after a proven stop), and `entry_supplied` (the paths of copied files and `app.log`). Those files, and any OTLP data from the entry, keep their source's trust.
- After the last test, a proof file that the account can write, or whose path passes through a folder that the account can change, fails with `missing`. The run names the path and reads no bytes of that file.
- An untrusted replay check also pins `manifest.json` of the base, for both live and recorded tests. The check `missing_base` fails if the base manifest does not record the untrusted mode and a proven stop. A recorded test does not use the proxy records of such a base.

The gate checks these trusted paths before it starts any test. The entry cannot read or write a private path, including the files in a private folder. It cannot write a protected path. It must be able to read the checkout.

| Role | Paths |
|---|---|
| Private | `.nookku/`, the tests folder, the gates folder, the Nookku home and the old home of the seal copies. |
| Private | The runner lock and scratch record in the gate account's home, and the credential file of the test gateway. |
| Private | The app spec answer key for each entry of the gate file, the key file of each test with the key `answers`, and each path in the policy key `answer_keys`. |
| Private | If one of these answer keys is named: the `gitdir` and `commondir` targets of the `.git` below, and the `objects` folder, because a commit or the index can hold a copy of the key. |
| Protected | The checkout, the gate file and its folder, each script, persona and spec file, including paths outside the checkout where the file rules permit them, and each replay base folder. |
| Protected | The tester's Claude Code and Codex folders, the test gateway key folder, the local Claude Code settings of the main checkout, any enabled Nookku installs of Claude Code, the Git and harness commands, the process-list command, and the gate and runner Python, libraries and import paths. |
| Protected | The first `.git` file or folder in or above the project, its `gitdir` and `commondir` targets, and the folder from Git's `core.hooksPath`, if set. |

Each write check includes every parent folder and every link target with its parents, because a write to a parent can replace a path. For a missing answer key the check uses the write rights of its parent. With a named answer key, a Git repository that borrows objects from another folder (`objects/info/alternates`) causes a refusal. The checks do not find another copy of an answer key, for example in another checkout or on a Git server that the entry can read. An unreadable required input, an invalid Git pointer or an unclear probe answer causes a refusal. When there is a `.git`, the gate reads `core.hooksPath` with the Git command. Exit 1 with empty output means that the key is absent. Any other error, or a missing Git command, causes a refusal.

The gate ledger and result have the same `entry_trust` object as an untrusted test. The computation gets this object from the ledger. A missing field makes no claim about the trust of the entry. The version stays `1`.

#### The pod runner

The untrusted entry mode has 2 runners. The account runner is the text above. The pod runner is for a Workspace pod with no root ([ADR 0003, amendment of 2026-12-11](docs/contributing/adr/0003-untrusted-gate-mode.md#amendment-of-2026-12-11), [#788](https://github.com/mohanraj00/nookku/issues/788)). The entry of each test runs in its own pod, the entry pod. The gate, the bridge, the tap and the proxies stay in the Workspace container. This section gives the record of a test of the pod runner, the proof of its stop and the rule of the check `entry_trust`. This version of Nookku computes the proof and verifies a result of the pod runner. "A run with the pod runner" gives the run, the pod starter and the connection of the runner.

**The record.** The manifest of a test of the pod runner has these keys:

| Key | Type | Meaning |
|---|---|---|
| `entry_trust` | object | Exactly `{"mode": "untrusted", "runner": "pod"}`. |
| `entry_stopped` | `true` or `false` | `true` only after the stop proof below. |
| `entry_supplied` | list of strings | As for the account runner: the paths of the files that the entry supplied. |
| `entry_pod` | object | The entry pod of the test. `uid`: the `metadata.uid` of the pod in the create answer. `image`: the `imageID` of the container `entry` in the status of the pod, which names the image with a digest. If the node has more than one reference to the image, the value can be another reference than the one of the config. Nookku does not compare the 2 values. `container_id`: the `containerID` of the container `entry`, as the bridge saw it while the container ran. Each value is a string that is not empty. The object can have other keys. |

The ledger and the result of a gate run with the pod runner have the same `entry_trust` object. A gate run uses 1 runner for each of its tests. The check `entry_trust` of a test passes only if all of these are true:

- The `entry_trust` of the manifest is exactly the `entry_trust` of the ledger.
- `entry_stopped` of the manifest is `true`.
- For the pod runner, `entry_pod` of the manifest has the form of the table.

Thus a ledger of the pod runner does not accept a test of the account runner, and a ledger of the account runner does not accept a test of the pod runner. The base test of an untrusted replay check also must have the `entry_trust` of the ledger, or the check `missing_base` fails. The rule of "Evidence of an untrusted entry" applies to a result of the pod runner with no change. A test with no `entry-targets.json` has no target proof, so each row of a proxy target is entry-supplied.

Nookku 1.2.0 and older refuse the value of the pod runner in `nookku gate verify` and exit with 2. Thus the version of the ledger and of the result stays `1`.

**The stop proof.** Process 1 of the container `entry` is a runner that starts the entry. The runner has the user ID of the entry, so it is in the untrusted domain. On a stop, it exits with the code 3, and the kernel then stops each process of the PID namespace of the container. The bridge does not trust the runner for this. It reads the pod from the cluster API, and it writes `"entry_stopped": true` only if the proof below has no reason. The proof is a function of 3 values, and it reads nothing else:

- the created pod: the pod object of the create answer;
- the seen container ID: the `containerID` of the container `entry` in a read of the pod while the container ran;
- the read pod: the pod object of a read after the stop.

The rules are in order. The proof gives the reason of the first rule that fails, or no reason if each rule passes. A key that must be absent can also be `null`.

| Rule | The proof needs | Reason |
|---|---|---|
| 1 | The created pod is a JSON object with the `kind` `Pod`. | `the create answer is not a pod object` |
| 2 | The read pod is a JSON object with the `kind` `Pod`. | `the read answer is not a pod object` |
| 3 | `metadata.uid`, `metadata.name` and `metadata.namespace` of the created pod are strings that are not empty, and the read pod has the same 3 values. | `the pod does not have the UID, the name and the namespace of the create answer` |
| 4 | `spec.restartPolicy` of the read pod is `Never`. | `the pod does not have the restart policy Never` |
| 5 | `spec.containers` of the read pod is a list of 1 container, with the name `entry`. `spec.initContainers` of the created pod and of the read pod are each a list of 1 container, with the same name and the same `image`. Each of the 2 values is a string that is not empty. | `the pod does not have 1 container with the name entry and the 1 init container of the create answer` |
| 6 | `spec.shareProcessNamespace`, `spec.hostPID`, `spec.hostIPC` and `spec.hostNetwork` of the read pod are each absent or `false`. | `the pod shares a process namespace or a host namespace` |
| 7 | `spec.ephemeralContainers` and `status.ephemeralContainerStatuses` of the read pod are each absent or an empty list. | `the pod has an ephemeral container` |
| 8 | `status.containerStatuses` of the read pod is a list of 1 status, with the name `entry`. | `the pod status does not have 1 container with the name entry` |
| 9 | `restartCount` of that status is the integer 0. | `the entry container has a restart count that is not 0` |
| 10 | The seen container ID is a string that is not empty, and `containerID` of that status is the same string. | `the entry container does not have the container ID that the bridge saw` |
| 11 | `state` of that status is an object with only the key `terminated`. `startedAt` and `finishedAt` of `terminated` are strings that are not empty. | `the entry container is not terminated with a start time and an end time` |
| 12 | `reason` of `terminated` is `Error`, and `exitCode` is the integer 3. | `the entry container did not end with the reason Error and the exit code 3` |
| 13 | `status.initContainerStatuses` of the read pod is a list of 1 status, with the name of the init container. Its `restartCount` is the integer 0. Its `state` is an object with only the key `terminated`, and `exitCode` of `terminated` is the integer 0. | `the init container did not end with the exit code 0` |

Rule 12 accepts only the exit code 3, because another record is not a proof. After a SIGKILL of the containerd shim, a container had the reason `Error` and the exit code 255 while its process still existed, in [5 of 5 pods](https://github.com/mohanraj00/nookku/pull/821#issuecomment-7511312880). In the measurement of these rules, [1,027 pods](https://github.com/mohanraj00/nookku/pull/821#issuecomment-7511312880) gave [544 proofs](https://github.com/mohanraj00/nookku/pull/821#issuecomment-7511312880), and [0 were false](https://github.com/mohanraj00/nookku/pull/821#issuecomment-7511312880). The measurement is valid only for its faults, with [Kubernetes 1.37.0 in kind, containerd 2.3.4 and runc](https://github.com/mohanraj00/nookku/pull/821#issuecomment-7511312880). If the proof gives a reason, the stop is not proven, and the test fails as a test of the account runner with no proven stop.

The cases in [`conformance/gate_entry_trust/pod_stop.json`](conformance/gate_entry_trust/pod_stop.json) give a created pod, a seen container ID and a read pod that prove a stop, and 1 change or more for each rule with the expected reason. The cases in [`conformance/gate_entry_trust/verify.json`](conformance/gate_entry_trust/verify.json) give a result of the pod runner that verifies, a ledger of one runner with a test of the other runner, a test of the pod runner with no proven stop and with no `entry_pod`, and a result that names another runner than its ledger.

#### A run with the pod runner

`nookku gate run FILE --subject S --entry-pod` selects the pod runner. A run takes `--entry-account` or `--entry-pod`, not the two. A gate file with `"entry_trust": "untrusted"` accepts each of the 2 options. This version of Nookku has the runner program, the protocol, the bridge side of the pod runner, the pod starter service and its client. The option is new in Nookku 1.3.0. `scripts/proof_entry_pod.py` ran a gate with the pod runner in a kind cluster, and each check passed ([results](proofs/entry-pod/results.json), [results.md](docs/results.md#an-untrusted-gate-entry-in-its-own-pod)). "The proof cluster" below is this cluster: kind v0.33.0 with Kubernetes v1.37.0, 2 nodes and the network of kind. A different cluster can give a different result. These rules fail closed: the template and the added keys of a created pod, the `PATH` and the commands of an image, the module `ctypes`, the owner of the scratch mount, the source address of a connection between 2 pods, and a network policy that is late for a new pod. If the cluster does not do what one of them expects, the test fails or the run refuses. These limits do not fail closed, and nothing in Nookku detects them: a connection of a pod to its node ("The probe"), and the 3 limits of the wait for the network policy ("The wait for the network policy").

Before it makes a gate folder, the run refuses in each of these cases. It exits with 2 and starts no test:

- The run has no pod starter, or the bridge cannot use it ("The client of the pod starter").
- The bridge has no IPv4 address for the entry pods ("The addresses").
- The egress answer of the project has a stdio MCP server with a variable (section 7.12). The wrapper of such a server uses an abstract Unix socket and the user ID of its peer, and the two do not cross a pod boundary.
- A variable of `entry_env` is not set, as for the account runner.
- The project copy is above a limit, or a read for it fails ("The project copy").
- The most deadline of the pod starter is below the deadline of an entry pod ("The probe").
- The probe of the network policy does not show that the cluster stops a pod with no entry label ("The probe"). This check is the last one, because it is the only one that makes a pod.

The run has no path check, because the entry has no file system of the Workspace container. The Workspace container needs no right on the cluster API.

**The pod starter.** The pod starter is the only part with rights on the cluster API. The bridge uses 4 operations:

| Operation | The bridge gives | The pod starter gives |
|---|---|---|
| create | The request, an object with 3 keys. `runner`: the text of the runner program. `address`: an object with `host`, `port` and `token`, the address where the runner connects and the token of the test. `limits`: an object with `deadline`, the most seconds of the pod. The bridge gives [3600 seconds](src/nookku/runner_pod.py), a chosen value. | An object with 2 keys. `request`: the pod object that the pod starter sent to the cluster API. `pod`: the pod object of the create answer, with no change. |
| probe | A request with the same 3 keys. | The 2 keys of create, for a probe pod ("The probe"). |
| read | The name of a pod of create or of probe. | The pod object of a read answer, with no change. |
| delete | The name of the pod. | Nothing. |

The pod starter makes the pod object from its own template ("The template of the pod starter"). A request gives no image, no command, no volume and no namespace. The template has 1 init container and 1 container with the name `entry`, as the stop proof needs. Process 1 of each of the 2 containers is the runner program: with the role `project` in the init container, and with the role `entry` in the container `entry`. If an operation fails, the test fails as for a stop that is not proven.

**The service of the pod starter.** `nookku pod-starter` runs the pod starter. It is an HTTP server. Its config gives the namespace of the entry pods, the image of the entry, the trusted image, the limits, and the file with the token of the Workspace. The service refuses to start if a config value is not valid ([`pod_template.json`](conformance/gate_entry_trust/pod_template.json), `configs`).

| Operation | Request | Answer |
|---|---|---|
| create | `POST /v1/pods`, with the request as a JSON object. | Status 200, with the 2 keys as a JSON object. |
| probe | `POST /v1/probes`, with the request as a JSON object. | Status 200, with the 2 keys as a JSON object. |
| read | `GET /v1/pods/NAME` | Status 200. The body has the bytes of the read answer of the cluster API, with no change. |
| delete | `DELETE /v1/pods/NAME` | Status 200, with the body `{}`. |

These rules apply to each request:

- The request has the header `Authorization: Bearer TOKEN`, with the token of the Workspace. The service compares the token in constant time, before it reads the body. A request with no token or a wrong token gets status 401 and no other data. A request with a method that the table does not have gets status 501 before this check. The token has [32 printable ASCII characters or more](src/nookku/pod_starter.py), else the service does not start.
- A request body has `Content-Length`, else the request gets status 411. It has at most [262144 bytes (256 KiB)](src/nookku/pod_starter.py), else the request gets status 413. The service has at most [16 open connections](src/nookku/pod_starter.py) and at most [256 pods](src/nookku/pod_starter.py) at one time, and it gives status 503 above a limit. A connection has one request. The service reads the header with the token in at most [5 seconds](src/nookku/pod_starter.py). After the token check, it reads the body in at most [30 seconds](src/nookku/pod_starter.py), and each write has the same limit. Each call of the cluster API has a limit of [30 seconds](src/nookku/pod_starter.py), and the service reads at most [4194304 bytes (4 MiB)](src/nookku/pod_starter.py) of its answer. The limit of a call includes the name lookup, the connect and the TLS handshake. Each limit is a chosen value.
- The request of create and of probe is a JSON object with exactly the keys `runner`, `address` and `limits`. `runner` is a string that is not empty, with no NUL character and at most [131071 bytes](src/nookku/pod_template.py) in UTF-8, because Linux permits 131,072 bytes for one argument of a command. `address` has exactly the keys `host`, `port` and `token`: an IPv4 address in its usual text form, an integer from 1 to 65535, and a string of 32 to 128 characters from `A` to `Z`, `a` to `z`, `0` to `9`, `-` and `_`. `limits` has exactly the key `deadline`, an integer from 1 to the most deadline of the config. A request that breaks a rule gets status 400 with the reason. Thus a request cannot name a namespace, an image or a command.
- The service makes each pod name itself: `nookku-entry-` or `nookku-probe-`, then [16 hexadecimal digits from 8 random bytes](src/nookku/pod_starter.py). Read and delete accept only a name that this process of the service made with create or probe, and that it did not delete. Each other name gets status 404, and the service does not call the cluster API. [300 seconds](src/nookku/pod_starter.py) after the deadline of a pod, the service deletes the pod and forgets its name. If a create fails, the service deletes the pod at once and again after [30 seconds](src/nookku/pod_starter.py), because the cluster can make the pod after the first delete. If a delete fails, the service keeps the name and tries the delete again after the same time, until it is successful or until the end of the name. Each failed delete gives a log line with the name of the pod and the status. After a new start, the service knows no earlier pod. Then the bridge cannot read the pod, and the stop is not proven.
- The service uses 3 calls of the cluster API, each only in the namespace of its config: create, read and delete of a pod. It sends the token of its service account, which it reads from the file for each call. The connection uses HTTPS with the CA file of the cluster. HTTP is permitted only to a loopback address, for a test, and HTTPS is not permitted to a loopback address. If the URL has a name and not an address, the service finds the address that it gives to the pods one time, at its start. For its own calls, it finds the address again at each call. If the cluster API does not answer in the limit or gives another status than success, the service gives status 502 with the status of the cluster API and no body of it. A delete of a pod that the cluster API does not have is a success.

The cases of the requests and of the pod names are in [`pod_template.json`](conformance/gate_entry_trust/pod_template.json), `requests` and `names`.

**The template of the pod starter.** The pod of create has these values. `pod_template.json` gives the exact object for the config of a toy shop, `entry`. It also gives the exact object of a probe pod, `probe` ("The probe").

| Part | Value |
|---|---|
| `metadata` | The name, the namespace of the config, and the labels `app.kubernetes.io/name: nookku` and `app.kubernetes.io/component: entry`. |
| `spec` | `restartPolicy: Never`, `automountServiceAccountToken: false`, `enableServiceLinks: false`, `activeDeadlineSeconds` with the `deadline` of the request, and `terminationGracePeriodSeconds` with [5](src/nookku/pod_template.py). |
| `spec.securityContext` | `runAsNonRoot: true`. `runAsUser`, `runAsGroup` and `fsGroup` have the user ID of the config. `seccompProfile` has the type `RuntimeDefault`. |
| `spec.volumes` | 2 `emptyDir` volumes, `project` and `scratch`. Each has the storage limit of the config as its `sizeLimit`. |
| Each container | The command `python3 -I -S -c TEXT ROLE`. The variables of the runner. `resources` with the CPU, the memory and the storage (`ephemeral-storage`) of the config, the same in `limits` and in `requests`. `securityContext` with `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` and `readOnlyRootFilesystem: true`. |
| `spec.initContainers` | 1 container, `project`, with the image `trusted_image` of the config. It mounts `project` at `/nookku/project`. |
| `spec.containers` | 1 container, `entry`, with the image `image` of the config. It mounts `project` at `/nookku/project` with `readOnly: true`, and `scratch` at `/nookku/scratch`. |

The config has these rules. `image` is the image of the container `entry`. `trusted_image` is the image of the init container `project` and of the probe pod. Each of them has a `sha256` digest of 64 hexadecimal digits after `@`, so the cluster cannot run another image with the same tag. The config must have the 2 values, and `trusted_image` has no default. The image of the entry can have tested code, so it is in the untrusted domain. The trusted image is in the trusted domain, because its `python3` gives the result of the probe and waits for the network policy of each entry pod. The service cannot check this: the person who writes the config must give a trusted image, for example the image of the pod starter. The namespace is a DNS label. The user ID is an integer from 1 to 2147483647, so the user is not root. The default is [65534](src/nookku/pod_template.py), the user `nobody` of most images. The most deadline is an integer from 1 to 86400. A quantity must have the form that the cluster API gives back, because the check of a created pod compares the text: the CPU is a number of cores from 1 to 9999, or a number of millicores with `m` that is not a multiple of 1000. The memory and the storage are a number with `Mi` or `Gi` that is not a multiple of 1024.

The template has only keys that the cluster API gives back with the same value. It has no key with the value `false`, 0 or an empty value that the cluster API omits, for example `hostNetwork: false`. I made this rule and the template from the type definitions of the cluster API. The proof cluster gave back each key of the template with the same value ([results](proofs/entry-pod/results.json), `measurements.entry_pods.spec_problems`). If the cluster API omits or changes a key of the template, the check of a created pod refuses the pod.

The template starts the runner in each of the 2 containers with the command `python3 -I -S -c TEXT ROLE`. `TEXT` is the `runner` of the request, and `ROLE` is `project` or `entry`. The command is the first process of the container, so the runner is process 1. The cluster finds `python3` with the `PATH` of the image. In the proof, the images are from `python:3.13-alpine`, and their `PATH` has the folder of `python3` ([results](proofs/entry-pod/results.json), `measurements.entry_pods.container`). Another image can have a different `PATH`. If the cluster does not find `python3`, the start of the test fails. The template gives these variables to the containers:

| Variable | Value |
|---|---|
| `NOOKKU_RUNNER_HOST` | The `host` of `address`. |
| `NOOKKU_RUNNER_PORT` | The `port` of `address`. |
| `NOOKKU_RUNNER_TOKEN` | The `token` of `address`. |
| `NOOKKU_RUNNER_PROJECT` | The project folder of the pod. If the variable is not set, the folder is `/nookku/project`. |
| `NOOKKU_RUNNER_SCRATCH` | The scratch mount of the pod. If the variable is not set, the mount is `/nookku/scratch`. |
| `NOOKKU_RUNNER_API_HOST`, `NOOKKU_RUNNER_API_PORT` | The address of the cluster API that the pod starter uses. Only the init container `project` and the probe container get the 2 variables. |

The runner makes one connection for each role, and the limit for the connect is [30 seconds](src/nookku/pod_entry.py). Each of the 2 images needs `python3` with the standard library. The file copy of the runner in the container `entry` uses the module `ctypes`. The image of the proof has it ([results](proofs/entry-pod/results.json), `measurements.entry_pods.container`). An image with no `ctypes` gives no file of the entry, and the test fails.

**The client of the pod starter.** The bridge reads 2 variables. `NOOKKU_POD_STARTER` is the URL of the service, in the form `http://HOST:PORT`. `NOOKKU_POD_STARTER_TOKEN_FILE` is the path of a file with the token of the Workspace. The run refuses before the first test if a variable is not set, the URL has another form, the bridge cannot read the file, or the token does not have 32 printable ASCII characters or more. Each operation has a limit of [60 seconds](src/nookku/pod_client.py), which includes the name lookup and the connect, and the bridge reads at most [8388608 bytes (8 MiB)](src/nookku/pod_client.py) of an answer. An answer that is late, too large, not JSON or not status 200 is a failed operation.

The connection between the bridge and the pod starter has no encryption. The token of the Workspace, the runner text and the token of each test go in clear text. The connection of the runner also has no encryption, and it carries the project copy and the variables of the entry. The connections of the entry to the proxies and to the receiver have no encryption, as in each test (the app speaks plain HTTP and plain Postgres to a proxy). In a test of the pod runner, their bytes are on the network between the 2 pods, with each secret that the entry sends to a backend. Thus the claim of the pod runner depends on the network of the platform: only the Workspace pod can connect to the pod starter, and no other party can read or change the packets between the pods. [`examples/pod-starter/pod-starter.yaml`](examples/pod-starter/pod-starter.yaml) has a network policy for the first condition. The platform must supply the second.

**The check of a created pod.** An admission step of the cluster can change a pod before the cluster API stores it, for example to add a container. Thus the bridge compares `pod` with `request` before it accepts a connection of the runner. It also needs the label `app.kubernetes.io/component` of `request` with the value `entry` for a pod of create, and with the value `probe` for a pod of probe, because the network policy uses this label. The check is a function of the 2 objects, and it reads nothing else. The rules are in order, and the check gives the reason of the first rule that fails:

| Rule | The check needs | Reason |
|---|---|---|
| 1 | `request` is a JSON object with the `kind` `Pod`. | `the request is not a pod object` |
| 2 | `pod` is a JSON object with the `kind` `Pod`. | `the create answer is not a pod object` |
| 3 | `metadata.name` and `metadata.namespace` of `request` are strings that are not empty, and `pod` has the same 2 values. | `the pod does not have the name and the namespace of the request` |
| 4 | `metadata.labels` of `pod` is the same object as in `request`, with the compare rule below, and so is `metadata.annotations`. An absent key is the same as an empty object. | `the pod does not have the labels and the annotations of the request` |
| 5 | `metadata.ownerReferences` of `pod` is the same list as in `request`, with the compare rule below, and so is `metadata.finalizers`. An absent key is the same as an empty list. An owner or a finalizer can change the life of the pod. | `the pod does not have the owner references and the finalizers of the request` |
| 6 | `spec` of `pod` is the `spec` of `request`, with the compare rule below. | `the pod spec is not the spec of the request: ` and the path of the first difference |

The compare rule is for 2 values, the value of `request` and the value of `pod`:

- 2 objects are the same if each key of the 2 objects is the same. The compare reads the keys in sorted order. A key of `request` must be in `pod`. A key that only `pod` has is a difference. In rule 6, it is not a difference if it is a permitted added key with a permitted value.
- 2 lists are the same if they have the same length and each element is the same as the element at its position.
- 2 other values are the same if they have the same JSON type and the same value. Thus `false` is not `0`.

The permitted added keys are the keys that the cluster API sets when a request does not have them. In `spec`: `dnsPolicy`, `preemptionPolicy`, `priority`, `schedulerName`, `serviceAccount`, `serviceAccountName`, `terminationGracePeriodSeconds` and `tolerations`. In each element of `spec.containers` and of `spec.initContainers`: `imagePullPolicy`, `terminationMessagePath` and `terminationMessagePolicy`. The list is a fixed list. I made it from the default values of the cluster API. The proof cluster added only keys of this list ([results](proofs/entry-pod/results.json), `measurements.entry_pods.keys_added_to_an_entry_pod`). A key that is not in the list gives a refusal, not an acceptance.

A wrong value of 3 of the added keys can weaken the isolation of the pod, so each has a rule for its value:

- `serviceAccountName` must be `default`. The service account is the identity of the pod for the cluster API.
- `serviceAccount` must be the `serviceAccountName` of `request`, or `default` if `request` has none.
- `tolerations` must be a list. Each element is an object with the `effect` `NoExecute`, the `operator` `Exists`, and the `key` `node.kubernetes.io/not-ready` or `node.kubernetes.io/unreachable`. It can also have `tolerationSeconds`, an integer, and no other key. Another toleration can put the pod on a node that the cluster keeps for other work.

Each other added key passes with any value: `dnsPolicy`, `preemptionPolicy`, `priority`, `schedulerName` and `terminationGracePeriodSeconds` in `spec`, and the 3 keys of a container. These keys do not change the containers, the volumes, the identity or the namespaces of the pod. A path names each key with a dot and each list position in brackets, for example `spec.containers[0].image`. The path of a list with another length is the path of the list.

If the check gives a reason, the bridge deletes the pod and the test fails as for a stop that is not proven. If the create answer has no pod name, the bridge deletes the pod with the name of `request`. The cases are in [`conformance/gate_entry_trust/pod_spec.json`](conformance/gate_entry_trust/pod_spec.json).

**The connection of the runner.** The runner program is one text of Python, with the standard library only ([`pod_entry.py`](src/nookku/pod_entry.py)). The bridge listens on its pod address ("The addresses"). The runner connects with TCP, one connection for each role. Each side sends frames. A frame is 1 byte for the kind, 4 bytes for the length of the payload as an unsigned number in network byte order, and the payload.

| From | Kind | Payload | Most bytes |
|---|---|---|---|
| runner | `H` | The hello: a JSON object with exactly the keys `v` (the number 1), `role` (`project` or `entry`) and `token`. | [1024](src/nookku/pod_frames.py) |
| runner | `P` | Empty. The project copy is in the project folder. | 0 |
| runner | `O`, `E` | Bytes of the standard output and of the standard error of the entry. | [1048576 (1 MiB)](src/nookku/pod_frames.py) |
| runner | `o`, `e` | Empty. The end of the standard output and of the standard error. | 0 |
| runner | `X` | The exit of the entry: a JSON object with exactly the key `code`, an integer from -255 to 255. A negative code is the number of a signal. | 1024 |
| runner | `F` | Bytes of the file stream. | 1048576 |
| runner | `f` | Empty. The end of the file stream. | 0 |
| bridge | `T` | Bytes of the project copy, a tar stream. | 1048576 |
| bridge | `t` | Empty. The end of the project copy. | 0 |
| bridge | `S` | The start object: a JSON object with exactly the keys `argv`, `cwd` and `env`. | 1048576 |
| bridge | `I` | Bytes for the standard input of the entry. | 1048576 |
| bridge | `i` | Empty. The end of the standard input. | 0 |
| bridge | `G` | Empty. The runner must send the file stream now. | 0 |
| bridge | `Q` | Empty. The runner must stop. | 0 |

Each limit is a chosen value, not a measurement. The bridge sends and records the bytes of `I`, `O` and `E` with no change. The tap is in the Workspace container, so it records the bytes at the trusted side, as with the account runner.

The start object has these rules. `argv` is a list of 1 string or more. `cwd` is the working folder as a path from the project folder, with `/` between its parts: `.` for the project folder itself, and no part that is empty, `.` or `..` in another path. `env` is an object of strings, and it is the full environment of the entry. A name of `env` is not empty and has no `=`. No string has a NUL character. The runner sets `HOME`, `TMPDIR` and `NOOKKU_TEST_DIR` to its scratch folder. The runner adds no `PATH`. If `env` has no `PATH`, a command with no `/`, for example `python3 agent.py`, finds a program only in the default path of Python, `/bin` and `/usr/bin`. An image can have its `python3` in another folder, for example `/usr/local/bin` in the `python` images of Docker Hub. Then the entry does not start. Thus the entry must give the full path of its program, or `entry_env` must have the name `PATH`. The value of `PATH` is then the value of the gate process in the Workspace container, not the value of the image. The bridge refuses a start object that breaks a rule and starts no pod.

The bridge makes a new token for each entry pod, from [32 random bytes](src/nookku/runner_pod.py). These rules apply to a connection:

- The first frame is the hello, and it comes in [10 seconds](src/nookku/runner_pod.py). The bridge compares the token in constant time. If the hello is late or not valid, has another role than the bridge waits for, or has a wrong token, the bridge closes the connection and sends nothing. It then waits for the next connection.
- The bridge accepts each role one time for a pod: first `project`, then `entry`. The entry can read the token of its runner. A later connection with the token gets no role.
- The bridge closes the connection for a frame with an unknown kind, a frame above its limit, an `H` or a `P` frame after the hello, an `F` or `f` frame before the bridge sent `G` or after the end of the file stream, an `O` or `E` frame after the end of its stream, a second end of a stream, an `X` frame that is not valid, or a second `X` frame. For the test, this is a closed connection.
- A closed connection before the end of the test is the end of the entry for the tap: the turn fails as for an entry that exited.
- Each frame of the bridge has one limit of [60 seconds](src/nookku/runner_pod.py), from the start of its send to its last byte. The limit includes the time that the frame waits for an earlier frame. If the runner does not take the full frame in that time, the bridge closes the connection. A runner that reads slowly does not get more time.
- At the stop, the bridge does not wait for a frame that the runner does not take. A frame of the stop has a limit of [1 second](src/nookku/runner_pod.py). The bridge does not send `Q` while another frame is in a send. In each of these conditions it closes the connection, and the stop proof and the delete of the pod come next.

The runner exits with the code 3 if it gets `Q`, if the connection closes or if a frame is not valid. It has no other exit of its own in the role `entry`. The exit codes of the role `project` are in "The wait for the network policy", and the exit codes of the role `probe` are in "The probe". The runner holds at most [16777216 bytes (16 MiB)](src/nookku/pod_entry.py) of input for an entry that does not read its standard input. Above that limit, it exits with the code 3. Each byte from the runner is data from the entry, and the stop proof does not use it.

The cases of the frame headers, the hello, the exit object, the start object and the order of the frames are in [`conformance/gate_entry_trust/pod_frames.json`](conformance/gate_entry_trust/pod_frames.json).

**The addresses.** The pod address of the bridge is the value of the variable `NOOKKU_POD_ADDRESS`. If the variable is not set, it is the local address of a TCP connection from the bridge to the pod starter. The address must be an IPv4 address in its usual text form, else the run refuses before the first test. The unspecified address `0.0.0.0`, a loopback address, a link-local address and a multicast address are not valid, also for the local address of the connection. With such an address, a pod connects to itself or to its node, and the probe shows nothing. The cases are in [`pod_peers.json`](conformance/gate_entry_trust/pod_peers.json), `bridges`. The run also refuses if the bridge cannot listen on the address. This version does not support an IPv6 address. For a test of the pod runner, these parts listen on the pod address and not on the loopback address: the listener for the runner, the backend proxies, the model API proxies, the HTTP MCP proxies, the Postgres proxies and the OTLP receiver. The tap stays on the loopback address, because only the relay connects to it. The variables of the entry have the pod address.

Each of these parts accepts a connection only from the entry pod of the test:

- The listener for the runner needs the token of the test in the hello.
- A proxy and the OTLP receiver compare the peer address of each connection with the addresses of the entry pod. The addresses are `status.podIP` and each `ip` of `status.podIPs`, from the read of step 3 of a test. The bridge gets them from the cluster API through the pod starter, not from the runner. If the peer address is not one of them, the part closes the connection and reads no byte of it. Before step 3 and from step 6, the list is empty, and the part closes each connection. If the read of step 3 gives no address, the start fails. The cases are in [`conformance/gate_entry_trust/pod_peers.json`](conformance/gate_entry_trust/pod_peers.json).
- The bridge also compares the peer addresses of the 2 connections of the runner with the addresses of step 3. If one of them is not an address of the entry pod, the network changes the source address, and the start fails. Thus a peer address check that cannot work does not give a test with no records.
- Each proxy and the receiver count the connections that they refuse for the peer address, from their start to their end. The bridge writes the counts to `bridge.log`. If a count is not 0, the test fails as for a failed copy of the entry files: no later test starts, and the aggregate verdict is never `pass`. The records can miss a call in this case. Thus another pod that can connect to the Workspace pod can make a test fail. This is a denial of service, and it fails closed.
- The OTLP receiver also needs a token of the test, [32 random bytes](src/nookku/bridge_runtime.py), in the header `X-Nookku-Token`. The entry gets it in the variable `OTEL_EXPORTER_OTLP_HEADERS`, which replaces a value of `entry_env`. An SDK prefers a variable for one signal, for example `OTEL_EXPORTER_OTLP_TRACES_HEADERS`. Thus the entry of a test with the receiver gets no variable `OTEL_EXPORTER_OTLP_SIGNAL_HEADERS` or `OTEL_EXPORTER_OTLP_SIGNAL_ENDPOINT` of `entry_env`, for each text in the place of `SIGNAL`. `bridge.log` names each variable that the bridge removed. The receiver compares the token in constant time, before it reads the body. A request with no token or a wrong token gets status 401 and writes no row. Thus an SDK that does not send the headers of this variable gives no telemetry.
- A live proxy has no token. The path and the headers of an HTTP request are data of the app, and the proxy sends and records them with no change. The start message of a Postgres connection is data for the database. Thus the peer address is the only check of a live proxy. A player keeps its token (section 7.10).

The peer address check needs a cluster network that does not change the source address of a connection between 2 pods. In the proof cluster, the source address is the address of the entry pod ([results](proofs/entry-pod/results.json), check `6-address`). If the network changes the address, the start of the test fails. An entry pod must not have the right to send a packet with another source address: the template drops each capability, and `NET_RAW` is one of them.

The network policy of the entry pods permits each port of the Workspace pod, because the ports of the proxies change for each test. Thus the entry can also connect to each other service that listens on the pod address, for example an SSH server of the Workspace. Nookku does not check the peer of such a service.

**The probe.** The network policies of the entry namespace permit a pod with the label `app.kubernetes.io/component: entry` to connect only to the Workspace pod, and they permit no connection of each other pod of the namespace ([`examples/pod-starter/pod-starter.yaml`](examples/pod-starter/pod-starter.yaml)). Some clusters do not enforce a network policy. Thus the run makes a probe before the first test:

1. The bridge makes a token and asks the pod starter for a probe pod. The `deadline` of the request is the deadline of an entry pod. Thus a pod starter that refuses this deadline refuses the run before the first test. The probe pod has the security values of the template, 1 container with the name `probe` and the image `trusted_image` of the config, no init container, no volume and the label `app.kubernetes.io/component: probe`. Its `activeDeadlineSeconds` is the `deadline` of the request, but at most [150](src/nookku/pod_template.py). The container gets the 2 addresses: `NOOKKU_RUNNER_HOST` and `NOOKKU_RUNNER_PORT` for the bridge, and `NOOKKU_RUNNER_API_HOST` and `NOOKKU_RUNNER_API_PORT` for the cluster API. It does not get the token of the request, because it sends no hello.
2. The bridge makes the check of a created pod. The pod must not have the entry label, and it must have the image of the request.
3. Process 1 of the container is the runner with the role `probe`. For [30 seconds](src/nookku/pod_entry.py), it starts a new try to connect to the listener of the bridge and a new try to connect to the cluster API, each [0.1 seconds](src/nookku/pod_entry.py). It does not wait for the end of an earlier try. It closes each connection and sends no byte. A cluster can enforce a policy late for a new pod, so the result comes only from the last [10 seconds](src/nookku/pod_entry.py). If a try to the bridge connected in this time, the exit code is 0. If only a try to the cluster API connected, the exit code is 5. If no try connected, the exit code is 4. If the runner started no try for more than [1 second](src/nookku/pod_entry.py) in this time, the exit code is 1.
4. The bridge accepts and closes each connection while the probe runs, because a full queue of a listener looks like a policy. If it cannot accept a connection, the run refuses. It reads the pod until the container `probe` ends, for at most [150 seconds](src/nookku/runner_pod.py). The probe passes only if the read pod has the image of the create answer, and the container `probe` is terminated with the reason `Error` and the exit code 4.
5. The bridge deletes the probe pod.

The exit code is the evidence, because the image of the probe is trusted. The connect to the cluster API is a second check, because a policy of the Workspace namespace for incoming connections also stops the first connect. Such a policy alone does not limit the entry pod. The run refuses in each other case: another exit code, a restart, another pod, another image, a pod that does not end in the limit, or a failed operation of the pod starter. The reason for the exit code 0 or for the exit code 5 says that the cluster does not enforce the network policy. The result of the pod is a function of the create answer and of a read answer, with the cases in [`conformance/gate_entry_trust/pod_probe.json`](conformance/gate_entry_trust/pod_probe.json).

The probe has these limits. It shows that the cluster stops a connection from a pod with no entry label to the bridge and to the cluster API. It does not show each rule of the policy, for example that an entry pod cannot connect to another address. It does not show the cause of a failed connect: a network that is not ready for 30 seconds gives the same result as a policy.

A network policy does not reliably stop a connection of a pod to its own node: to the kubelet, to a service in the host network, to a DNS cache of the node, or to the metadata address of a cloud. Nothing in Nookku detects this. In the proof cluster, the policy stopped each connection of an entry pod to its own node and to the metadata address ([results](proofs/entry-pod/results.json), `measurements.node_connections`). This is no evidence for another network. If the cluster API runs on the node of the pod, the connect to it can be successful although the cluster enforces the policy. Then the run refuses or the start of the test fails.

**The wait for the network policy.** A cluster can enforce a network policy late for a new pod. The pod can then connect to each address for a short time. In the proof cluster, 9 of 10 new pods with no wait connected, the last time at 0.781 seconds after the start of the program ([results](proofs/entry-pod/results.json), `measurements.policy_delay`). Thus the init container `project` of each entry pod waits until the policy is active, and the cluster starts the container `entry` only after the end of the init container with the exit code 0. The init container has the trusted image, so the image of the entry cannot change the wait. The 2 containers have the same network namespace and the same address, so a policy that is active for the init container is also active for the entry.

The init container does these steps:

1. It connects to the bridge with the role `project`. This connection shows that the network of the pod is ready.
2. It gets the full project copy and sends `P`.
3. It starts a new try to connect to the cluster API each [0.1 seconds](src/nookku/pod_entry.py). It does not wait for the end of an earlier try, because a policy can drop a packet, and then a try gets no result. It closes each connection and sends no byte.
4. If no try connected for a continuous quiet time of [3 seconds](src/nookku/pod_entry.py), it exits with the code 0. The quiet time starts at the end of a step of 0.1 seconds in which no try connected. Each try that connects starts the quiet time again. This is also true for a try that started before the quiet time and connects later. If the runner started no try for more than [1 second](src/nookku/pod_entry.py), the quiet time also starts again.
5. If the quiet time does not come in [30 seconds](src/nookku/pod_entry.py) after step 2, it exits with the code 6. If another step fails, it exits with the code 1.

The runner keeps at most [64 open tries](src/nookku/pod_entry.py) for an address. At the limit, it closes the oldest try before it starts a new one. The oldest try is then older than the quiet time. The runner reads the result of each try during the 0.1 seconds after its start and 1 time after that. Thus a slow runner also reads each result, and a step that takes more than 0.1 seconds cannot show that a policy is active. Each limit is a chosen value.

While the bridge waits for a connection of the runner, it reads the pod. It reads the pod again before it sends the start object. The start of the test fails in each of these cases, and the bridge sends no start object. If the init container ends with an exit code that is not 0, the cluster does not start the container `entry`, so no code of its image runs. The result is a function of the create answer and of a read answer, with the cases in [`conformance/gate_entry_trust/pod_init.json`](conformance/gate_entry_trust/pod_init.json):

| The read pod | Reason |
|---|---|
| It does not have the 1 init container of the create answer, with the same name and the same `image`. | `the pod does not have the init container and the image of the create answer` |
| The init container is terminated with the exit code 6. | `the network policy was not active for the entry pod in the time limit: the init container connected to the cluster API` |
| The init container is terminated with another exit code that is not 0. | `the init container did not end with the exit code 0` |

The wait has these limits, and nothing in Nookku detects them:

- The check uses 1 address, the cluster API. A policy that is active for this address and late for another address is not detected.
- A policy that a person removes or changes during a run is not detected for an entry that runs.
- A cluster API that gives no answer for the quiet time looks like an active policy.

**The project copy.** The init container gets a copy of the project folder as a tar stream and writes it to the project folder of the pod. The container `entry` mounts that folder with read access only. A path of the project is in the copy if none of these is true ([`pod_copy.json`](conformance/gate_entry_trust/pod_copy.json)):

- Its first part is the state folder `.nookku` or the old state folder `.verbatim-relay`.
- One of its parts is `.git`. A Git folder can hold a copy of an answer key.
- It is in the tests folder of the run, if that folder is in the project folder. A test folder can hold a copy of an answer key.
- It is in a private folder of Nookku, if that folder is in the project folder: the seal folder (`NOOKKU_HOME`), the old seal folder (`VERBATIM_RELAY_HOME`) and the folder of the test gateway key (`NOOKKU_TEST_KEY_DIR`).
- It is the file of `NOOKKU_POD_STARTER_TOKEN_FILE`, if that file is in the project folder. The token gives the right to make a pod.
- It is an answer key or is in a folder of answer keys: the path of the app spec answer key of an entry of the gate file, the key file of a test with `answers`, or a path of the policy key `answer_keys`.

Each compare of a part ignores case and uses the Unicode form NFC. A backslash in a path is a mark between 2 parts, as `/` is, so a file name with a backslash cannot pass as a path that is not private. The copy has regular files, folders and symbolic links. A link stays a link, and the copy does not read its target. The copy does not have a special file, or a regular file that is the same file as an answer key by its device and its file number. This rule also applies to the target of an answer key path that is a link, and to the target of a link in a folder of answer keys. The bridge compares the device and the file number again when it opens a file for the copy. The copy has at most [1073741824 bytes (1 GiB) of file data and 100,000 paths](src/nookku/pod_copy.py). These are chosen values. The run makes this check before the first test and refuses a project that is above a limit. If the project is above a limit at the start of a later test, or a read fails, that test fails before the entry starts. The reason does not name a file of the project.

**The files of the entry.** The runner makes the folder `entry` in the scratch mount, and its own user ID is the owner. This folder is the scratch folder: `HOME`, `TMPDIR` and `NOOKKU_TEST_DIR` of the entry. The file copy refuses a folder that the user ID of the runner does not own, so the runner makes its own folder in the mount. In the proof cluster, root owns the scratch mount and the group of the pod can write to it ([results](proofs/entry-pod/results.json), `measurements.entry_pods.container`). Before the stop, the bridge sends `G`. The runner then stops each other process of the container, and it sends the files of `app-state/` and the model session files as the file stream. No trusted process can read the scratch folder after the end of the container. The file stream has the form and the limits of the file copy of the account runner ([`entry_probe.py`](src/nookku/entry_probe.py)): a line with a JSON object for each file, with exactly the keys `type` (`file`), `name` and `size`, then the bytes of the file, and a last line `{"end": true}`. The bridge checks each line and writes each file itself, into a new folder. It refuses the stream in each of these cases:

- A name is not a path below `app-state/` or a path of a model session file, has a part that is empty, `.` or `..`, has more than 32 parts, or occurs 2 times.
- A size is not an integer from 0 to 67108864 (64 MiB), the stream has more than 10,000 files, or the sizes give more than 536870912 bytes (512 MiB).
- A line has another key or another type. Thus a link or a special file cannot be in the stream.
- The stream ends before the last line, has bytes after the last line, or does not end in [60 seconds](src/nookku/runner_pod.py).

If the bridge refuses the stream, it copies no entry file, the test fails and no later test starts, as for a failed copy of the account runner. The bridge still stops the pod and needs the stop proof. The cases are in [`conformance/gate_entry_trust/pod_files.json`](conformance/gate_entry_trust/pod_files.json).

**A test of the pod runner.** The bridge does these steps for the entry of a test:

1. It makes the token, asks the pod starter to create the pod, and makes the check of the created pod.
2. It accepts the connection with the role `project`, sends the project copy and waits for `P`. The init container then waits for the network policy ("The wait for the network policy").
3. It accepts the connection with the role `entry`. It then reads the pod until the status of the container `entry` has a state with only the key `running` and a `containerID`. This is the seen container ID of the stop proof. The same read gives the addresses of the entry pod for the proxies and the receiver. The peer addresses of the 2 connections must be in these addresses ("The addresses").
4. It sends the start object. The limit for the steps 1 to 4 is [120 seconds for the 2 connections and 30 seconds for the container ID](src/nookku/runner_pod.py). The 120 seconds include the project copy and the wait for the network policy. The `activeDeadlineSeconds` of the pod also includes them. A read of the pod that started before a limit can end after it, and its own limit is [60 seconds](src/nookku/pod_client.py). If the start fails before the bridge has the container ID, no read can prove the stop. The bridge then reads the pod 1 time and deletes it, and the stop is not proven.
5. At the end of the test, it sends `i` and waits for the exit of the entry, as for the account runner. It sends `G`. The runner is process 1 of the container. It sends SIGKILL to each other process of the container and waits for the end of each one, for at most [10 seconds](src/nookku/pod_entry.py). Thus no process can change a file during the copy. A runner that is not process 1 stops only the entry process, so the template of the pod starter must make the runner process 1 of the container. If a process does not end in that time, the runner exits with the code 3 and sends no file. The bridge then reads the file stream. The bytes of the stream stay data from the entry.
6. It makes the list of the addresses of the entry pod empty. It sends `Q` and closes the connection. It reads the pod until the stop proof has no reason, for at most [60 seconds](src/nookku/runner_pod.py).
7. After the proof, it writes `"entry_stopped": true` and `entry_pod` to the manifest, and it deletes the pod. `entry_pod.image` is the `imageID` of the container `entry` in the read pod of the proof. If that pod has no `imageID`, the stop is not proven. If the delete fails after the proof, the stop stays proven, because the container cannot start again. The bridge then writes the failed delete to `bridge.log` of the test, and the pod object stays in the cluster. The pod starter tries the delete again.
8. After the end of each proxy and of the receiver, it writes the counts of the refused connections to `bridge.log`. If a count is not 0, the test fails ("The addresses").

Each time limit is a chosen value. If the proof does not come in its limit, the bridge deletes the pod and the stop is not proven. Then the test has the reason of the proof, no later test starts, and the aggregate verdict is never `pass`. A failed step 1 to 4 has the same result, because the bridge cannot prove the stop of a pod that did not run its runner. The bridge does not observe the targets of the proxies for a test of the pod runner, so the test has no `entry-targets.json`, and each row of a proxy target is entry-supplied ("Evidence of an untrusted entry"). The target check of the account runner compares the user ID of a local listener with the user ID of the entry, and an entry pod has no user ID in the Workspace container. A proxy of such a test resolves the name of its target for each connection. The entry has no process ID in the Workspace container, so the manifest keys `entry_pid` and `entry_pid_start` have the value `null`.

#### Evidence of an untrusted entry

Each test row of an untrusted result has `entry_supplied`, a sorted list of check names. A name occurs only if a limit covers the check and trusted items alone do not show that it passes. A limit can come from the app spec, as pinned by the ledger, from the gate file, from a total that covers the test, or from a link of a required case with `must_pass`. The limits added by a recorded test also apply. The verdict uses all items, as in the normal mode.

Model session files, OTLP spans and logs, driver queries made from spans, and `app-state/` come from the entry. The trace does not read `app-state/`. Rows with `transport: "stdio"` are entry-supplied. The rows show what the wrapper passed on, and the answers come from a process of the entry. The bridge writes the row before the copy, so a failed copy can also leave a row. The entry can start the server directly, so a missing row does not show that no call occurred. If the wrapper cannot reach the bridge and the entry hides its failure, the bridge has no connection from which to report the attempted launch. Tool results in a model API request and the answer to an MCP elicitation also come from the entry. A proxy record can contain both trusted and entry-supplied parts. The tap reply is the subject of the test.

| Check | When a limited check is in the list |
|---|---|
| `citation_not_read` | A locator has no matching trusted result. Use the citation check of section 8.6 with the results of backend, Postgres and HTTP MCP proxies whose targets pass the checks below. A tool span of the app is never a trusted result. Thus with `citation_evidence` `app`, a locator that only a span resolves counts as in the default mode, and the check is in the list. `nookku gate verify --no-entry-supplied` refuses such a result. The case `app_span_result` of [`evidence.json`](conformance/gate_entry_trust/evidence.json) gives the form. |
| `reply_not_from_model`, `turn_without_model` | A checked turn lacks trusted model output that satisfies the check. Use direct model API responses from targets that pass the checks below. A request, or a model call of a harness that the trace only counts, proves neither check. The configured match rule applies to a reply. A null reply or a match of `off` needs no output for `reply_not_from_model`. |
| `missing_trace_point` | A row uses a session or OTLP item, or its When counts tool calls from a session. Also include the check if the trace points do not pass with trusted backend and model API items alone. |
| `action_without_approval` | A row can use an action other than a trusted backend or HTTP MCP action, or an approval other than a tap message or a trusted backend call. Also include the check if the approval check does not pass with the trusted items alone. |
| `tool_error`, `command_failed`, `span_error`, `model_error`, `item_between_turns` | Always. The entry can omit an item or its error. |
| `database_error`, `call_cut`, `mcp_task_unfinished` | The test has a source of the check whose evidence is entry-supplied or unavailable. The sources are driver queries and Postgres for `database_error`, Claude Code calls, backend, MCP and Postgres for `call_cut`, and MCP for `mcp_task_unfinished`. The task check can read status from the app, also with an HTTP server outside the account. Without a second message during a turn, `call_cut` needs no call items. |
| `unseen_call`, `driver_without_span`, `other_without_span`, `otel_tool_not_in_session` | Always. The entry can omit or supply a span or log. |
| `server_not_from_app`, `session_inferred`, `version_untested` | Always. The entry can omit or change a session file. |
| `retrieval_miss` | Always. The check reads the result of a search call, and this version classifies no source of that result as trusted. |
| `backend_error`, `model_api_error` | The test has a proxy of the check whose target evidence is entry-supplied or unavailable. |
| `agent_error`, `repeated_reply`, `citation_missing`, `citation_out_of_scope`, `answer_key_mismatch`, `answer_key_missing`, `replay_changed`, `replay_miss` | Never. These checks read the tap, the answer key or the recorder's replay facts. |
| Each other check, including `trace_points_unread` | Always. `trace_points_unread` can report an error while the trace checks items from the entry. |

The gate computes the list again from sealed records. The ledger pins the SHA-256 of each such file that the computation reads, including the tap, the proxy records, and the target check file when present. A proxy file absent from the seal and its ledger pins has no rows. For a recorded test it also pins the target check file of the base when present. Missing pins or invalid records cannot prove a check. The existing seal and pin checks still apply to the files that determine the verdict. The computation does not use a list of supplied evidence from a manifest.

**Proxy targets.** In untrusted mode the bridge checks the TCP targets of the backend, model API, HTTP MCP and Postgres proxies before it starts the entry and after it proves the last stop. Each check resolves the target and connects to each address. It sends no data or credential. The bridge waits at most 1 second for each round of checks. This is the limit in [the target check](src/nookku/gate_targets.py). A refusal or timeout changes no verdict.

During the test, a proxy connects only to the addresses of the `before` observation of its target, in their order. It does not resolve the name again, because the name can give another address for a short time. The host name stays the same in the `Host` header and in the TLS check. If no address accepts the connection, the call fails as for a target that does not answer. If the `before` observation is null, the proxy resolves the name for each connection, and the rows of this target are entry-supplied.

The bridge writes `entry-targets.json` before the seal. The object has `v` with value `1`, `entry_uid` with the numeric UID of the entry, and `targets`. Each key in `targets` is a proxy name. Its value has `before` and `after`, each null if the check failed, or a list of observations, one per address. An observation has `address` (the numeric IP address, with a scope for a scoped IPv6 address), and `listener` (null for a remote address, or an object with the numeric `uid` and `inode` of the local listening socket). The file has no URL, user, password, query or path.

Both observations of a target must have the same nonempty address set, all local or all remote. For each local address, the bridge must find exactly one possible listening socket in `/proc/net/tcp` and `/proc/net/tcp6`. A socket bound to all addresses of its family can be a match. The UID must differ from the entry UID in both observations. The UID and inode must be the same before and after. If the file, target or either observation cannot be used, the rows from that target are entry-supplied.

A player runs in the bridge and makes no network connection. A replay response gets the class of the matched row in the pinned base record. A player alone gives no proof about the original server. If the base has no target proof for that row, the response is entry-supplied. The bridge does no target check and writes no target file in normal mode.

A server that repeats its input can give a trusted row with text that the entry selected. An `entry_supplied` name describes the sources of evidence. It makes no claim that the evidence is false.

**Recorded tests.** A test with `"recorded": true` in its `replay` object is a recorded test (#758). It runs with the recorded backends of its base test, with the steps of `nookku replay <script> --recorded --base <base> --verdict` (section 7.10, "Recorded backends"). Each other test is a live test: it calls its backends. A gate file can have live tests and recorded tests.

- Each rule of section 7.10 applies with no change: the players and their tokens, the match rule of a request, the config key `replay_ignore`, the copies in `base/`, the manifest key `replay`, and the default limit 0 of `replay_changed` and of `replay_miss`. Thus a changed reply or a miss fails the check `verdict` of the test, unless a row of the app spec gives the class another limit.
- A recorded test uses the egress answer of the manifest of its base test, not the answer of the run. The run still reads its own answer in step 1, also if each test is a recorded test.
- The start of a recorded test refuses a base test that it cannot use (section 7.10): a base with no seal copy, a seal that is not intact with a `same` copy, a base file that does not have the SHA-256 of the seal copy, or an egress part with no player. Then the test does not run, and its only check is `missing_test`, with the reason of the refusal.
- The replay check of a recorded test does not change: the check `changed_turns` compares the replies with the limit `changed`.
- The ledger and the result name each recorded test (below). A test with no `recorded` in its `replay` object of the result is a live test, so a reader does not take a recorded `pass` for a live one.
- `"recorded": false` is the same as no key: the ledger and the result of the test are the ones of a test with no key. Thus a gate file with no recorded test gives the result of Nookku 1.0.0, and a gate folder of 1.0.0 still verifies.
- The gate file version stays `1`. Nookku 1.0.0 and older refuse a `replay` object with a key that is not `base` or `changed`, so an older Nookku runs no test of a gate file with the key `recorded`, and exits with 2. It does not run a recorded test as a live test.
- A recorded test with a simulated user does not exist, because a gate run never starts one. Nookku keeps no cache of model responses across different scripts: the players of a test use only the records of its own base test.

**Total limits.** A gate limit is the most findings of one check in one test. A total limit is the most findings of one check in all the tests of the gate file, or in a group of its tests (#757). For example, a pass bar can be "at most 2 answer key mismatches in the 90 tests of this gate". Each total limit is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `check` | string | A check of section 8.6. A model issue class is refused, as for a gate limit. |
| `most` | integer | The most findings of the check in the tests of the total: a whole number from 0 to 999999999. The author gives a count. A rate or a percentage is not a total limit. |
| `group` | string | Optional. The name of a group of `groups`. Without it, the total has all the tests of the gate file. |

- `groups` is an object. Each key is the name of a group, with the form of a test id (section 7). Each value is a list of 1 or more names of tests of the gate file, each name one time. A test can be in more than one group. A group with no total limit is valid, and it changes no result.
- 2 total limits cannot have the same `check` and the same `group`.
- A total limit is added to the gate limits and to the limits of the app spec. It does not replace them.
- The count of a test for a total limit is the count that its verdict uses for the class (section 7.14). The result uses the count only if the check `evidence` of the test passes and `verdict.json` is the verdict that the check `verdict` computes again. The count of the total is the sum of these counts.
- An adjudicated answer key mismatch does not count in a verdict (section 7.17). But an adjudication changes `verdict.json`, so a gate result cannot hold a test with an adjudication (section 7.17, "After an adjudication"): the check `verdict` of that test fails. Thus the count of a test of a gate result is always the count of `findings.json`.
- A total limit is not provable if one of its tests gives no such count: the test did not run, a check before `verdict` failed, `verdict.json` is not the computed verdict, the class has no valid count, or the test is inconclusive (below). The total then has no count. The test that did not run or that failed already fails the gate, and an inconclusive test already makes the gate `inconclusive`, so the total adds nothing. If a test with the verdict `pass` gives no count, the total adds a problem (below). Thus a gate never has the verdict `pass` with a total limit that is not provable.
- The gate file version stays `1`. Nookku 1.0.0 and older refuse a gate file with a top key that is not `v`, `tests` or `proofs`. Thus an older Nookku runs no test of a gate file with the key `groups` or `totals`, and exits with 2. It does not ignore a total limit.

**Required cases.** A green gate says that its tests passed. It does not say which behavior has no test. The list of required cases names each behavior that the gate must show, and the result gives each case a state (#857). A person writes or accepts the list. Nookku does not know if the list is complete. The table Coverage of the report (section 9.3) is another thing: it tells which parts of the app the records can see. `cases` is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `list` | list | 0 to 1000 cases. |
| `previous` | string | Optional. The path of an earlier gate file, relative to the folder of the gate file. |
| `removed` | list | Optional, only with `previous`. One object `{"id", "reason"}` for each case that the earlier file has and this list does not have. An object can be absent. |

Each case is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `id` | string | A stable id. It has the form of a test id (section 7) and is unique in the list, also when case is ignored. |
| `text`, `source` | string | One line of 1 to 1000 characters: what the case is, and where it comes from, for example a rule of the app spec. |
| `checks` | list | 0 to 50 links. A link says which check of which message shows the case. |
| `must_pass` | boolean | Optional. The default is `false`: the case changes no verdict. |

A link has the keys `test`, `question`, `check` and the optional `turn` of a link of a fault variant (below), with these differences:

- `check` is `answer_key_mismatch`, `retrieval_miss` or `action_without_approval`. A link of `action_without_approval` also has `action` and `source`: the `Action` and the `Source` of 1 row of the approvals (section 7.18), because 2 rows can have the same action.
- The gate file can have no test with the name `test`. This is the sign of a deleted test. A name that differs from the name of a test only in case is refused.
- The limit of a link is 0 for its message, also if the gate permits more findings of the check.

**The state of a link.** The first row that applies gives the state:

| Order | Facts | State |
|---|---|---|
| 1 | The gate file has no test with the name. | `uncovered` |
| 2 | The script of the test does not have the message, or not at `turn`. | `unobserved` |
| 3 | A check of the test fails that is not `verdict` or `limits`, or `verdict.json` is not the computed verdict or has a problem. | `unobserved` |
| 4 | The test is inconclusive (section 8.13). | `unobserved` |
| 5 | `findings.json` has no row that checked the message. | `unobserved` |
| 6 | The row shows a violation. | `failed` |
| 7 | The row shows no violation. | `passed` |

The rows of `findings.json` are these. `answer_key_mismatch` uses the row of `answers` with the turn and the question. `retrieval_miss` uses the row of `retrieval` with the turn and the question. `action_without_approval` uses the object of `approvals` with the action and the source, and its row of `turns` with the turn. If 2 rows apply, or if the counts are not integers with 0 <= `without_approval` <= `actions`, the link is `unobserved`. If the app did not do the action in the turn, the link is `unobserved`: a check with 0 actions shows nothing. An adjudication (section 7.17) does not change a state.

**The state of a case.** A case has the state `failed` if a link is `failed`. Else it is `uncovered` if it has no link, or if a link is `uncovered`. Else it is `unobserved` if a link is `unobserved`. Else it is `passed`. Thus 1 deleted test makes a case with 2 links `uncovered`. Only the normal subject gives a state. A run of a fault variant never does.

- **`must_pass`.** A case with `must_pass` `true` that is not `passed` adds the problem `The required case <id> is <state>.` to `problems`, so the verdict is `fail`. There is 1 exception: if each link of the case that is not `passed` is `unobserved` for an inconclusive test, the case adds no problem, and the verdict is `inconclusive` if nothing else fails. The fault variants run only if the verdict with the cases is `pass`.
- **An earlier list.** If the gate file has `previous`, the caller gives the SHA-256 of that file with `--previous-cases`. Thus the author of the gate file cannot select another file alone. The run reads the file before the first test, compares its SHA-256, and puts a copy as `previous.json` into the gate folder. If `run.json` has `previous_cases` and the gate file has no `previous`, or the reverse, the result cannot be used. The result names each case of the earlier list with an id that this list does not have, with its reason or with `no reason given`. A removed case changes no verdict.
- The run exits with 2 and starts no test if the file and `--previous-cases` do not agree, if only one of them is given, if the earlier file is not a valid gate file, if `removed` has an id that is not a removed case, or if a script has the message of a link more than one time and the link has no `turn`.
- **No list.** A gate file with no `cases` gives the same `run.json` and `result.json` as before. The output of `nookku gate` then has the line `Required cases: unknown. The gate file has no list of required cases.`
- The output gives the count of each state and the line of each case that is not `passed`. It gives no percentage, because 10 easy cases can hide the 1 rule that matters.

The cases with a name that starts with `cases_` and `refused_cases_` in [`conformance/gate/`](conformance/gate/) give each state.

**Fault variants.** A gate can be green because its tests ask nothing about the important behavior. A fault variant shows that a test of the gate can fail (#859). It is an entry of the app with 1 planted fault. The user makes it. Nookku does not change the code of an app. The gate runs the normal subject first and then each variant, and it passes only if it finds each planted fault. Each variant is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `name` | string | The name of the variant. It has the form of a test id (section 7) and is unique in the list, also when case is ignored. |
| `entry` | string | The name of an entry in `entries` (section 7.1). |
| `expect` | object | The finding that the variant must give: a link (below). |
| `timeout_seconds` | integer | The time limit of all the tests of the variant together, from 1 to 86400 seconds. |
| `tests` | list of strings | Optional. The part of the gate that the variant runs: 1 or more names of tests, each name one time. Without it, the variant runs each test. The variant runs them in the order of the gate file. |

A link names one answer of one test. It is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `test` | string | The name of a test of the gate file. |
| `question` | string | The exact message of the script. For a structured input, it is the canonical JSON text of the input object (section 6). The answer key checks the input type of the turn. |
| `check` | string | `answer_key_mismatch`. This version accepts no other check. |
| `turn` | integer | Optional. The number of the message in the script, from 1. It is necessary only if the script has the message more than one time. |

The toy shop has the variant `old-stock`, which reads the count of yesterday:

```json
{"v": 1, "tests": [
  {"name": "stock", "script": "scripts/stock.jsonl", "limits": {"answer_key_mismatch": 0},
   "answers": {"file": "keys/stock.json", "field": "count", "match": "number", "tolerance": "0"}},
  {"name": "refunds", "script": "scripts/refunds.jsonl"}],
 "variants": [
  {"name": "old-stock", "entry": "old-stock", "timeout_seconds": 60, "tests": ["stock"],
   "expect": {"test": "stock", "question": "How many teapots?", "check": "answer_key_mismatch"}}]}
```

- The test of `expect` must be in the part. It must have the key `answers`, and its `limits` must have 0 for `answer_key_mismatch`.
- Each test of the part must have the same `entry`, and no test of the part can have `replay`. The command of the entry of the variant must not be the command of the normal entry.
- A gate file with `variants` cannot have `entry_trust`, and a run of it refuses `--entry-account` and `--entry-pod`. In these modes, Nookku does not know how the entry ended (section 7.2).
- **The digest.** The caller gives the digest of each variant with `--variant NAME=DIGEST`, because a build can change it. It has the rule of the subject, and Nookku does not interpret it. 2 variants can have the same digest, for example 1 test image with 2 options. A missing digest, a digest of an unknown name, 2 digests for one name or a digest that is the subject is refused.
- If the script of the test of `expect` has the message more than one time and the link has no `turn`, the run refuses the gate file.
- Each refusal of this list has exit code 2. The run then starts no test and writes no folder.

**A part of the gate.** A gate can have thousands of questions, so a variant can run a part of it. A part is a list of full tests. It is never a part of a script, because a test is one conversation, and fewer messages are another conversation.

- `found` in a part is sufficient. The limit of the check is 0, so 1 wrong answer fails the gate, and the result of another test cannot change this.
- `missed` in a part says only that these tests did not find the fault. The tests that did not run can find it.
- Nookku computes the size of the part and this reason. It takes no reason from the user.
- A total limit applies only to the normal subject, because a part can have fewer tests than the total.

**The run of the variants.** The variants run only if the normal subject has the verdict `pass`. The run reads the proof files before the first variant. Each variant runs its tests from the copies in `inputs/`, with the entry of the variant and with no other change. Each test has its own test folder. The tests of a variant can change the state of the project, for example a database. The user must make this state new for each test.

**The time limit of a variant.** At the limit, the gate stops the test: the bridge closes the stdin of the entry, and then it stops the process group with SIGTERM and with SIGKILL (section 7.2). The gate starts no other test of this variant. It writes the name of the test into `run.json`. If a message with `during` waits at the limit, the gate does not send it. `relay.jsonl` has no row for a turn whose result comes after the bridge started to end the test, because a row after the seal breaks the seal. The stop of the test comes after the limit, so a test can end some seconds later. The limit reads the clock from the start of the first test of the variant, so the preparation and the start of each test, and the end of each test before the last one, count.

**The result of a variant.** The first row that applies gives the `result` and the `reason`:

| Order | Facts | `result` | `reason` |
|---|---|---|---|
| 1 | The normal subject does not have the verdict `pass`. | `not_started` | `normal_not_passed` |
| 2 | The script of the test of `expect` does not have the message, or not at `turn`. The variant does not run. | `missed` | `question_absent` |
| 3 | The normal test has no checked answer for this turn, because the answer key does not have the question with an answer. The variant does not run. | `missed` | `question_not_checked` |
| 4 | The time limit of the variant ended a test. | `timeout` | `time_limit` |
| 5 | No test of the part started. | `not_started` | `start_failed` |
| 6 | A test of the part has no test id, or `run.json` does not have one row for it. | `run_error` | `test_not_run` |
| 7 | The check `evidence` of a test fails, or its `trace.jsonl` is not the file that `run.json` pins. | `run_error` | `record_not_valid` |
| 8 | The check `turns` of a test fails: a message has no reply. | `run_error` | `no_reply` |
| 9 | Another check of a test fails that is not `verdict` or `limits`, or `verdict.json` is not the computed verdict or has a problem. | `run_error` | `record_not_valid` |
| 10 | The manifest of a test does not tell how the entry ended (section 7.2). | `run_error` | `entry_end_unknown` |
| 11 | The entry failed at its end (section 7.2), and the entry of the same normal test did not end in the same way. | `run_error` | `entry_failed` |
| 12 | A test has an outside failure that no good call followed (section 8.13). | `run_error` | `outside_failure` |
| 13 | The answer of the variant is a mismatch, and a call failed that did not fail in the normal test (below). | `run_error` | `failed_call` |
| 14 | The answer of the variant is a mismatch. | `found` | `zero_limit` |
| 15 | The check `verdict` or `limits` of a test fails. | `wrong_finding` | `other_finding` |
| 16 | Each check passes. | `missed` | `no_finding` |

- Rows 7 to 12 read each test of the part, in the order of the rows: row 7 for each test, then row 8 for each test. Thus an error in one test is never hidden by a finding in another test.
- A question with no reply gives an `answer_key_mismatch` finding (section 7.17). Row 8 comes before row 14, so it is never `found`. The same is true for a reply that did not come before the limit of the tap (section 4.3).
- The answers of rows 3, 13 and 14 are the rows of `answers` in `findings.json` with the turn of the link.
- **A failed call.** Row 13 reads the calls of the test of `expect`, from its start to the turn of the link. A call in no turn counts too. These are failed calls: a `tool_error`, `command_failed`, `span_error`, `database_error`, `model_error`, `egress_denied` or `questions_lost` finding, and an `http` item or a model API answer of `trace.jsonl` with an error, or with the status 401, 403 or 500 and more. For an `http` item and for a model API answer, a refused connection and the status 429 are not in this list, because row 12 reads them. A failed call of the same kind in the same turn of the normal test does not count: the normal app gave the correct answer with it.
- `found` permits other findings. The object of the variant names each failed check.

A variant that is not `found` adds the problem `The variant <name> is <result>: <reason>.` to `problems`, so the verdict is `fail`. There are 2 exceptions. If the normal subject does not have the verdict `pass`, a variant adds no problem. A variant with the reason `outside_failure` adds no problem, and the verdict is `inconclusive` if nothing else fails. Thus the verdict is `pass` only if the normal subject passes and each variant is `found`. Version 1 of the result gets no new verdict and no new exit code.

A pass with variants shows that the gate finds these planted faults. It does not show that the gate finds another fault. If an app hides a failed call that no record shows, its wrong reply looks the same as a planted fault.

The cases with a name that starts with `variant_` and `refused_variant_` in [`conformance/gate/`](conformance/gate/) give each result.

**Proof files.** A proof file is a file that a test or an analysis made, for example a measure report. Each proof file is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `path` | string | The path of the file. It is relative to the folder of the gate file, and unique in the list. |
| `max_age` | integer | The most age of the file in seconds, a whole number from 1 to 999999999. |
| `bound` | object | Optional. An object with only the keys `field` and `most`. `field` is a list of 1 to 32 strings: the keys of the field, from the top object of the file. `most` is the most value of the field, a JSON number. A JSON integer of any size is compared exactly, with no change to a float. |

- The check reads only the declared file. It does not depend on the tool that made the file, and it uses no model.
- The run reads each proof file after the last test, because a test can make the file. It opens the path for read without a wait, and reads it only if it is a regular file.
- The age is the time of the read minus the modified time of the file, both in whole Unix seconds. The run records both times. Thus `nookku gate verify` gives the same result at a later time.

The result of each proof file names each failure with one of these reasons:

| Reason | The proof file fails if |
|---|---|
| `missing` | The run cannot read the file, or the path is not a regular file. If this reason occurs, the proof file has no other reason. |
| `stale` | The age is less than 0 or more than `max_age`. |
| `above_limit` | Only for a proof file with `bound`. The value of the field is more than `most`. The reason also occurs if the file is not UTF-8 JSON, has a key 2 times in one object, has no such field, or the value is not a number, because then the run cannot show that the value is in the bound. |

**Run.** `nookku gate run <file> --subject <digest> [--previous-cases SHA256] [--variant NAME=DIGEST ...] [--entry-account NAME | --entry-pod] [--root DIR] [--tests-dir PATH] [--json]`:

1. It reads the gate file and checks the subject: 1 to 512 characters with no control character. Nookku does not interpret the subject. It reads the egress answer (section 7.11). It reads and checks the key file of each test with `answers` ("The answer key of a test"). If one of these is not valid, it runs no test, writes no folder and exits with 2.
2. It makes the gate folder `.nookku/gates/<gate id>/`. The gate id is `gate-<date>-<time>-<8 hex digits>`. The random part keeps 2 gate ids different when 2 projects share `NOOKKU_HOME`, because the seal copies of all projects are in one folder. The folder is not in the tests folder, so a gate folder never looks like a test. It writes the bytes of the gate file as `gate.json`.
3. Before the first test starts, it copies the bytes of each declared file of each test into `inputs/<name>/`: the script as `script.jsonl` or `script.json` (the form of section 7.10), the persona file as `persona`, and the key file of a test with `answers` as `answers.json`, from the bytes of step 1. If a script or a persona file cannot be read, or breaks a rule of section 7.10, that test does not run. Then each other test runs in order from the copy of its script, with the steps of `nookku run --script --verdict` (section 7.10). Thus a change of a source file during the run has no effect, also when an earlier test makes the change. The run also keeps the bytes of each copy. Before each test starts, the files in `inputs/<name>/` must be these bytes, or that test does not run. Before the run seals the folder, it writes `gate.json` and each copy again from these bytes, and the checks use these bytes. Thus a test that changes a later copy cannot change the result. Each test uses the same egress answer. After the last test, the run removes the answer, as a test start does.
4. After the last test of the normal subject, it reads each proof file, and keeps its bytes. It writes each copy as `proofs/<n>`, where `<n>` is the number of the proof file in `proofs`, from 1. Before the run seals the folder, it writes each copy again from these bytes. Then it runs each variant ("Fault variants").
5. It writes `run.json`, then `result.json`, and seals the gate folder (section 7.4). The copy of the seal is `~/.nookku/seals/<gate id>.json`.
6. It verifies the result with the rule of "Verify" below, and prints the lines of each test, one line for each test, and the aggregate verdict. The line of a recorded test has the text `recorded backends of <base>`. For each total limit, the output has the line `Total <check> in <scope>: <count>, <verdict>. The limit is <most>.`, or `Total <check> in <scope>: not provable. The limit is <most>.` For each variant, it has the line `Variant <name>: <result>. <text>`

The exit code is 0 if the verified aggregate verdict is `pass`, 3 if it is `inconclusive`, and 1 if it is `fail` or the result cannot be sealed or verified.

**A stop of the gate.** If `nookku gate run` gets SIGINT or SIGTERM, it ends the current test, starts no other test, and writes no result. In untrusted entry mode, it proves the stop of the entry as for each test. Then it ends with the same signal. The gate folder has no seal, so `nookku gate verify` cannot use it. If the signal comes after the start of the write of `result.json`, the run is complete: it ignores the signal, prints its result and exits with the code of the result. If the gate gets SIGKILL, it can do nothing, for example at the time limit of a program that calls it. The bridge of a test in the default mode then ends the test itself (section 7.10, "The owner of a test"). In untrusted entry mode, the bridge is in the gate process, so processes of the entry can continue. The next run with the account stops them before its first test, and an entry pod ends at its own deadline.

**`run.json`.** The ledger of the run:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `gate` | string | The gate id. |
| `subject` | string | The subject digest. |
| `tests_dir` | string | The absolute path of the tests folder of the run. |
| `entry_trust` | object | Only if the run uses the untrusted entry mode. It names the mode and the runner. |
| `tests` | list | One row for each declared test, in the order of the gate file. |
| `proofs` | list | Only if the gate file has the key `proofs`. One row for each declared proof file, in the order of the gate file: `path`, `sha256` (the SHA-256 of the bytes that the run read, or `null`), `modified` (the modified time of the file in whole Unix seconds, or `null`), `checked` (the time of the read in whole Unix seconds) and `error` (why the run could not read the file, or `null`). |
| `previous_cases` | string | Only if the gate file names an earlier list of cases. The SHA-256 of the caller. |
| `access` | list | Only if the gate file has the key `access`. One object for each access group (section 7.22): `name`, `marker_sha256` and `script_sha256`. |
| `variants` | list | Only if the gate file has the key `variants`. One object for each variant, in the order of the gate file: `name`, `digest`, `timeout` (the name of the test that the time limit ended, or that did not start because of it, else `null`) and `tests` (one row for each test of the part that the run started or could not start, with the keys of a row of `tests`; an empty list if the variant did not run). The `files` of such a row also pin `trace.jsonl`. The `config_sha256` of such a row does not have `discovery.json`, because the run removes the egress answer before the first variant (section 7.11). The row of `tests` of each test that an `expect` names pins `trace.jsonl` too. |

Each row has `name`, `test` (the test id, or `null` if the test did not run), `error` (why the test did not run, or `null`), `entry`, `policy`, `spec`, `config_sha256` and `files`. The run reads `entry`, `policy`, `spec` and `config_sha256` from the project before the first test starts, as a test start does (sections 7.1 and 7.9). They are `null` if the test did not start. A tested entry can change a project file, so the run does not read them again between tests. `files` pins the SHA-256 of each file of the test folder that the checks read, from the copy of the test seal: `manifest.json`, `findings.json`, `verdict.json`, `audit.json`, `relay.jsonl` and the script copy. For a test with `replay`, `files` also pins `tap.jsonl`, and the row has `replay`: an object with `base` and `files`. Before the first test starts, `files` pins the SHA-256 of `relay.jsonl` and `tap.jsonl` of the base test, from the copy of its seal. Thus a test of the run cannot change the base. If the base test has no folder or no seal copy, `files` is empty. For a recorded test, the object also has `"recorded": true`, and `files` also pins `manifest.json`, `backend.jsonl`, `model_api.jsonl` and `mcp.jsonl` of the base test, each only if the copy of its seal names it. These are the manifest that gives the egress answer and the records that the players use (section 7.10). The object of another test has no key `recorded`. If the app spec of the start has compared records (section 7.23), the object also has `"records": true`, and `files` of the object and `files` of the row also pin `trace.jsonl`. The object of another test has no key `records`. A later `nookku trace` of the test changes the test seal (section 7.4), so it breaks the gate result.

| Key in a test row | Type | Meaning |
|---|---|---|
| `verdict_limits` | list of strings | In an untrusted ledger, the names of the app spec limits pinned before the first test. A missing or invalid list makes the result unusable. |
| `answer_key` | object | Only for a test with `answers`. The manifest key `answer_key` that the test must have: `file`, `sha256`, `source`, `version`, `field`, `match` and `tolerance` ("The answer key of a test"). The run makes it before the first test starts. A row of a test with no `answers` does not have the key. |

**`result.json`.** The result. Each field comes from the other files of the gate folder and the pinned files of the tests:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | The format version of the result, `1`. It is not the gate file version. |
| `gate` | string | The gate id. |
| `subject` | string or null | The subject digest of `run.json`. It is `null` if `run.json` has no string there. |
| `gate_sha256` | string | The SHA-256 of `gate.json`. |
| `verdict` | string | `fail` if `problems` or `reasons` is not empty. Else `inconclusive` if a test is inconclusive (below) or an access group is inconclusive (section 7.22). Else `pass`. Thus a gate run with an inconclusive test never has the verdict `pass`. |
| `problems` | list of strings | Each problem of `run.json` (below). Then each problem of a total limit (below), in the order of `totals`. Then each failed group of a plan (section 7.21). |
| `reasons` | list of objects | One object `{"test", "check"}` for each check that fails in a test with the verdict `fail`, in the order of `tests`. Then one object `{"proof", "check"}` for each failure of a proof file, in the order of `proofs`: `proof` is the path, and `check` is the reason. |
| `entry_trust` | object | Only if the ledger records the untrusted entry mode. It names the same mode and runner. |
| `tests` | list of objects | One object for each declared test, in the order of the gate file: `name`, `test`, `verdict` and `checks`. A test with `replay` also has `replay`: `base` (the base test id), `test` (the new test id), `most` (the declared limit), `changed` (the count of changed turns) and `turns` (the number of each changed turn, from 1). `changed` and `turns` are `null` if the check `changed_turns` did not compute them. For a recorded test, `replay` also has `"recorded": true`, and `base` is then the test that gave the recorded responses. The `replay` of a live test has no key `recorded`. A test with `persona` also has `persona`: an object with `persona` and `goal` from the copy in `inputs/`, and `sha256`, the SHA-256 of the copy. It is `null` if the copy is missing or breaks the rule of section 7.10. |
| `proofs` | list of objects | One object for each declared proof file, in the order of the gate file: `path`, `sha256` (the SHA-256 of the copy, or `null`), `age` (in seconds, or `null` if the file is missing), `value` (the number of the field of `bound`, or `null`), `verdict` (`pass` if `failures` is empty, else `fail`) and `failures`: one object `{"reason", "text"}` for each failure, in the order of the table of reasons. The key is in the result only if the gate file has the key `proofs`. Thus a gate file with no key `proofs` gives the result of Nookku 0.5.7, and a gate folder of 0.5.7 still verifies. |
| `inconclusive` | list of objects | One object `{"test", "reason", "calls", "retried"}` for each row with more `calls` than `retried` of each inconclusive test (below). The key is in the result only if a test is inconclusive. |
| `totals` | list of objects | One object for each declared total limit, in the order of the gate file: `check`, `group` (the name of the group, or `null` for all the tests), `most` (the declared limit), `tests` (the count of the tests of the total), `count` (the total, or `null` if the total is not provable), `verdict` (`pass` if `count` is `most` or less, `fail` if it is more, `null` if the total is not provable), `unproved` (the name of each test that gives no count, in the order of the gate file) and `text` (the reason of a total that is above its limit or not provable, else `null`). The key is in the result only if the gate file has the key `totals`. Thus a gate file with no total limit gives the result of Nookku 1.0.0, and a gate folder of 1.0.0 still verifies. |
| `cases` | object | The required cases: `previous_sha256` (or `null`), `list` and `removed`. Each object of `list` has `id`, `text`, `source`, `must_pass`, `state` and `checks`: each link with its `turn`, its `state` and a `text` for a person. Each object of `removed` has `id`, `text`, `source` and `reason`. The key is in the result only if the gate file has the key `cases`. |
| `normal_verdict` | string | The verdict of the normal subject with no variant. The key is in the result only if the gate file has the key `variants`. |
| `variants` | list of objects | One object for each variant, in the order of the gate file (below). The key is in the result only if the gate file has the key `variants`. Thus a gate file with no variant gives the same `run.json` and the same `result.json` as before. |
| `plan` | object | The plan, the attempt and the earlier attempts (section 7.21). The key is in the result only if the run has a plan. |
| `groups` | list of objects | One object for each group of runs of the plan (section 7.21). The key is in the result only if the run has a plan. |
| `access` | list of objects | One object for each access group, in the order of the gate file (section 7.22). The key is in the result only if the gate file has the key `access`. |

Each object of `variants` has these keys:

| Key | Type | Meaning |
|---|---|---|
| `name`, `entry`, `digest` | string | The values of the gate file and of the caller. `digest` is `null` if `run.json` has no valid digest. |
| `expect` | object | The link: `test`, `question`, `check` and `turn`. `turn` is the number of the message in the script, or `null` if the script does not have it. |
| `result`, `reason`, `text` | string | The result, its reason and one text for a person. |
| `tests` | list of objects | One object `{"name", "test"}` for each test of the part. `test` is the test id, or `null` if the test did not run. |
| `tests_total` | integer | The count of the tests of the gate file. |
| `questions`, `questions_total` | integer or null | The count of the checked answers of the normal subject in the tests of the part, and in all its tests: the rows of `answers` in `findings.json`. `null` if the normal subject does not have the verdict `pass`. |
| `failed` | list of objects | One object `{"test", "check"}` for each check that fails in a test of the variant. |
| `outside_failures` | list of objects | Only if a test of the variant has an outside failure that no good call followed: the rows of `inconclusive`, for these tests. |

**Version 1 of the result is frozen.** A rollout controller reads `v`, `verdict`, `subject`, `gate`, `reasons` and `problems`, and `files["result.json"]` of the copy of the seal. A later release of the same major version of Nookku can add an optional field to the result or to an object of a list, and a new value of `check`. It does not remove or rename a field of the table, it does not change a type, and it adds no value of `verdict`. Such a change needs a new major version of Nookku and a new value of `v`. A controller for version 1 stops if `v` is not the integer 1. The same rule holds for the exit codes of `nookku gate run` and `nookku gate verify`, and for the keys of the JSON object that `nookku gate verify --json` prints: `gate` and `result` if the result can be used, else `error`, with `gate` if a gate folder is found. [docs/reference/gate-result.md](docs/reference/gate-result.md) is the contract, with a JSON Schema of the result. The case is [`conformance/compat/gate_result_v1.json`](conformance/compat/gate_result_v1.json).

A test has the verdict `pass` if each of its checks passes, and `fail` if a check fails. A test with an outside failure that no good call followed has the verdict `inconclusive` in place of these (below). Each check is an object `{"check", "verdict", "text"}`. `text` is `null` for a pass, else the reason. The checks of a test, in this order:

| Check | It passes if |
|---|---|
| `missing_test` | The test ran: its row has a test id and no error. If this check fails, the test has no other check. |
| `evidence` | The seal of the test folder is intact, its copy is `same`, and each pinned file used for the verdict has its SHA-256 in the copy of the seal and in the bytes that the check reads. If this check fails, the test has no later check. |
| `script` | The script copy of the test folder and the `script` of the manifest have the SHA-256 of the script in `inputs/`. |
| `entry` | The `entry_name` of the manifest is the declared `entry`, or `null` if the test declares none, The `entry`, `policy` and `spec` of the manifest are the ones of the row. Each file of the `config_sha256` of the row has the same SHA-256 in the `config_sha256` of the manifest. A test start adds state files, so the manifest can have more files. |
| `entry_trust` | For an untrusted run, the manifest has the mode and runner of the ledger, and `entry_stopped` is true. |
| `answers` | Only for a test with `answers`. The `answer_key` of the row has the `field`, the `match` and the `tolerance` of the gate file, with an empty `field` for a test with none and the `tolerance` `null` for `exact`. Its `sha256` is the SHA-256 of `inputs/<name>/answers.json`. That copy follows the rules of the key file (section 7.17), and its `source` and `version` are the ones of the object. A path of `answer_keys` in the `policy` of the row is the `file` of the object, or a folder above it. The manifest key `answer_key` of the test is this object, and `answer_key.json` has its `sha256` in the copy of the test seal. Thus the trace of the test used the key that the run read before the first test. |
| `verdict` | `verdict.json` is the verdict that section 7.14 computes again from `manifest.json` and `findings.json`, and it is `pass`. A gate run has no evaluation, so a limit of an issue class (section 9.4) fails this check for each test. |
| `limits` | Each gate limit is the count of its class in the verdict, or more. A class with no valid count fails. |
| `audit` | `audit.json` has `exit` 0, no break and no error (section 3). |
| `turns` | The `turn` rows of `relay.jsonl` are one row for each message of the script, in order, each with the same `said` and `ok` true. |
| `second_message` | Only for a test whose script has a message with `during` (section 7.10). `second_messages` of `findings.json` has a row for each such message, with the number of the message as `turn` (section 8.3). Thus the test fails if the entry got such a message after the reply of the turn before it. |
| `codex_hooks` | The Codex hooks did not change during the test (section 7.8). |
| `missing_base` | Only for a test with `replay`. The row pins the declared base, the base folder exists, its seal is intact with a `same` copy, and `relay.jsonl` and `tap.jsonl` of the base have the pinned SHA-256 in the copy of its seal and in the bytes that the check reads. The `recorded` of the row must be `true` for a recorded test, and the row of a live test must have no such key. For a recorded test, `manifest.json` of the base must also be pinned, and it and each other pinned file of the base must have the pinned SHA-256 in the same 2 places. For a row with `records`, `trace.jsonl` of the base must be pinned in the same way. If this check fails, the test has no check `recorded`, no check `changed_turns` and no check `changed_records`. |
| `recorded` | Only for a recorded test. The manifest key `replay` of the test (section 7.10) has the declared base as `base`, and its `files` are the pinned SHA-256 of `relay.jsonl`, `tap.jsonl`, `backend.jsonl`, `model_api.jsonl` and `mcp.jsonl` of the base, and of its `trace.jsonl` for a row with `records`, with no other file. Thus the players of the test used the records that the run pinned before the first test. A test that ran live fails this check. |
| `changed_turns` | Only for a test with `replay`. The count of changed turns of the base test and the new test is `changed` or less. The text gives the count, the limit and the number of each changed turn. If a record is not valid, the check fails. |
| `changed_records` | Only for a test with `replay` whose app spec has compared records (section 7.23). The compare of the pinned `trace.jsonl` of the base test and of the new test gives no more findings of each class than its limit. |
| `outside_failures` | Only for a test whose `findings.json` has a key `outside_failures` that breaks the rule of section 8.13. The check always fails, and it is the last check of the test. Thus the result never uses counts that are not valid. |

**Inconclusive tests.** A provider that is at its rate limit, or a service of the test that refuses each connection, makes a test fail when the app did not change. The trace counts these calls in the key `outside_failures` of `findings.json` (section 8.13). The check uses no model, and `findings.json` is a pinned file. The result uses the key only if the check `evidence` of the test passes:

- A test whose `findings.json` has a valid key gets the same rows as `outside_failures` in its object of `tests`.
- If a row has more `calls` than `retried`, a call failed and no good call followed it. The test then has the verdict `inconclusive`, with any result of its checks. The object keeps each check, and a check that fails is not in `reasons`.
- If each call of each row is retried, the test keeps the verdict of its checks. The result still records the rows.
- `result.json` has the key `inconclusive` only if a test is inconclusive: one object `{"test", "reason", "calls", "retried"}` for each row with more `calls` than `retried` of each inconclusive test, in the order of `tests`. The count of inconclusive tests is the count of the different `test` values.
- An inconclusive result is not a pass and not a fail. The app did not show a defect, and the test did not show that the app is correct. Run the gate again when the limit is gone or the service runs.
- A result with no such test has no key `inconclusive` and no key `outside_failures`. Thus it is the result of an earlier version of Nookku, and a gate folder of that version still verifies.

The problems of `run.json`:

| Problem | Text |
|---|---|
| `v` is not 1, or `gate` is not the gate id. | `run.json does not name this gate run.` |
| The subject is not valid. | `run.json has no valid subject.` |
| The count of rows is not the count of declared tests. | `run.json does not have one row for each declared test.` |
| 2 rows name one test id. | `run.json names one test for 2 declared tests.` |
| The count of proof rows is not the count of declared proof files. | `run.json does not have one row for each declared proof file.` |
| A proof row has another path, a SHA-256 that is not the SHA-256 of the copy, or times that are not whole numbers. | `run.json does not pin the copy of the proof file <path>.` |

A declared test with no row fails `missing_test` with the text `The ledger has no row for the test.`

The problems of a total limit. `<scope>` is `all tests`, or `the group <name>`:

| Problem | Text |
|---|---|
| The total is above its limit. | `The total of <check> in <scope> is <count>, the limit is <most>.` |
| The total is not provable, and a test with the verdict `pass` gives no count. | `The total of <check> in <scope> is not provable. These tests give no count: <names>.` |

A total above its limit is a problem and not an object of `reasons`, because version 1 of the result has only 2 forms of a reason (below). The object of `totals` has the same text. A total that is not provable for a test that failed or that is inconclusive has the text in its object only.

**What a result covers.** The verdict tells that the recorded runs of the declared tests met the declared limits. It does not tell which findings had no limit or which messages no key checked (#855). Thus the text output of `nookku gate run` and `nookku gate verify` has a summary before the line of the verdict. The summary and the line of the verdict, which gives the subject, have 10 lines at most:

| Line | Content |
|---|---|
| `What this result covers:` | The start of the summary. |
| `Tests that ran` | The count of the live tests and the count of the recorded tests that ran. |
| `Checks with a limit` | The count of the checks of section 8.6 and of the model issue classes with a limit in 1 or more tests, and their names. If a check has no limit in some of the counted tests, the line gives the count of the tests with the limit. A check that only a required case with `must_pass` limits has the text `required cases only`. |
| `Findings with no limit` | The count of the findings of the checks of section 8.6 that have no limit in their test, and the names of the checks. If such a check has no valid count in a test, the line names the check and the test, because the count is not known. |
| `Graded turns` | The count of the messages whose reply or search an answer key checked, and the count of all the messages of the scripts. A turn is graded if `answers` or `retrieval` of `findings.json` has a row for it. A graded turn can have a wrong answer. |
| `Limits on a check with no source` | The count of the limits on a check that `no_source` of `findings.json` names (section 8.6), each with its test. Such a limit passes, and it shows nothing. |
| `Tests not in these counts` | Only if a test gives no count: it did not run, its records changed, or its records are not those of the declared script and entry. |

- A limit of a test comes from the app spec, the `limits` of the gate file or a total limit whose tests include the test. The default limits of a recorded test also apply.
- A link of a required case with `must_pass` limits only the message of its question. A finding of that message is not in `Findings with no limit`. A finding of the same check in another message is in it, if the check has no other limit.
- The checks are in the order of the table of section 8.6, and then the model issue classes. A line names 8 items at most, and then it gives the count of the others.
- The tests of the fault variants are not in the summary.
- `nookku gate verify` computes the summary from the bytes that it verified. It reads no file again. If the result cannot be used, there is no summary.
- The summary changes no verdict and no exit code. It is not in `result.json` and not in the JSON output. A summary with no gap does not show that the agent is correct in general.

The cases `coverage_*` in [`conformance/gate/`](conformance/gate/) give the lines in `expect_coverage.json`: a wrong answer with no limit and messages that no key checks, a limit on a backend check with no backend record, a recorded test with no gap, a total limit and a required case that limit only a part of the findings, and an action that no required case limits.

**Verify.** `nookku gate verify [GATE] [--root DIR] [--tests-dir PATH] [--json] [--entry-trust untrusted] [--no-entry-supplied]` checks a gate result. `GATE` is a gate id or the path of a gate folder. Without it, the command checks the newest gate folder. A process uses the result only if each of these is true, else the result cannot be used:

1. The seal of the gate folder is intact, and its copy is `same` (section 7.4).
2. The process reads each file of the copy of the seal one time, and its SHA-256 is the SHA-256 in the copy. The copy covers `gate.json`, `run.json`, `result.json` and each copy of a proof file.
3. For each test of `run.json`, the process reads each pinned file one time for the check `evidence` or for the evidence lists. For a test with `replay`, it also reads each pinned file of the base test one time, for the check `missing_base`. For a recorded test, these are also the manifest and the proxy records of the base.
4. The result that the process computes again from these bytes is the same as `result.json`. Thus the process computes each total limit and the result of each variant again from the pinned files of the tests. A result of Nookku 0.5.9 or older has no key `persona` in a test. If `result.json` is the computed result with no key `persona` in each test, the process uses `result.json`. The persona is a record only, so this changes no verdict.

With `--entry-trust untrusted`, a result with no `entry_trust` field or another mode cannot be used. Without this option, a result with no field keeps its old exit code and output. Removing the field from an untrusted result breaks verification because the sealed ledger still has it. If the field is present in `run.json` or `result.json`, it must be exactly `{"mode": "untrusted", "runner": "account"}` or exactly `{"mode": "untrusted", "runner": "pod"}` ("The pod runner"). Both forms of verify exit with 2 for any other value and name the file with the fault. `--entry-trust untrusted` accepts each of the 2 runners. A consumer that requires one runner compares `entry_trust.runner` of the verified result with that runner, for example in the output of `nookku gate verify --json`. Both also exit with 2 for a missing or invalid `verdict_limits` list in a test row of an untrusted ledger. See the cases in [`conformance/gate_entry_trust/`](conformance/gate_entry_trust/).

Both forms also exit with 2 if an `entry_supplied` list is missing, invalid or differs from the computed list. For each correct nonempty list, the text output names the test and the checks. With `--no-entry-supplied` a nonempty list causes exit 2. This option requires `--entry-trust untrusted`. Without it, verify gives a usage error with exit 2.

`gate verify` exits with 0 if the result can be used and its verdict is `pass`, with 1 if it can be used and its verdict is `fail`, with 3 if it can be used and its verdict is `inconclusive`, and with 2 if no gate folder is found or the result cannot be used. For each test with outside failures, the output has the line `Outside failure in <name>: <reason>, <calls> calls, <retried> retried.` If a test is inconclusive, the output has the line `Inconclusive tests: <count>. Run the gate again.` If the result cannot be used, the output gives the reason, and the failed checks of the new computation, 3 at most.

**Read a result with no Nookku.** `result.json` is plain JSON. A reader takes `verdict` and `subject`, and compares `subject` with the digest that it expects, because the subject is only what the caller gave. Only the verdict `pass` is a pass: a reader stops for `fail` and for `inconclusive`. A compare of the SHA-256 of `result.json` with the copy of the seal shows that `result.json` did not change. It does not check the test folders: only `nookku gate verify` does. [docs/how-to/gate-a-release.md](docs/how-to/gate-a-release.md) gives the commands.

**The trust claim of each mode.** A result with no `entry_trust` has only the claim of the default mode.

| Mode | What a `pass` claims | What it does not claim |
|---|---|---|
| Default | The sealed records of the declared tests meet the checks of the gate file. A change after the seal makes `nookku gate verify` fail, if the process that made the change cannot write the copy of the seal. | That the tested code did not change a record, a later test or the gate folder before the seal. |
| Untrusted entry (`--entry-account`) | The claim of the default mode, and also: the entry did not write the tap records, the proxy records, the gate folder or the copies of the seals, before or after the seal. It did not write the checkout or the inputs of a later test. The bridge proved the stop of each process of the entry before it copied the files and sealed the test. | That the data from the entry is true ("Evidence of an untrusted entry"). That each call of the entry is in a record: a call around the proxies is not. That the gate file, the scripts and the app spec are the correct ones. |
| Untrusted entry, pod runner (`"runner": "pod"`) | The claim of the default mode, and also: the entry did not write the tap records, the proxy records, the gate folder or the copies of the seals, before or after the seal. It did not write the checkout or the inputs of a later test. The bridge proved the stop of the container of the entry from the pod object of the cluster API ("The pod runner") before it sealed the test. | The items of the row above. That the files of the entry are from the time after the stop: the runner sends them before the stop. That a person or a process with rights on the cluster API did not change or replace the entry pod. |

The claim of the account runner depends on the accounts of the operating system. It does not include a process of the gate account or of root, for example tested code that another step runs with the gate account. It does not include a fault of the kernel or of sudo. [docs/how-to/gate-untrusted-code.md](docs/how-to/gate-untrusted-code.md) gives the setup and the limits.

The claim of the pod runner depends on the platform: the API server, the kubelet, the container runtime, the kernel of the node, and the network policy that permits the entry pod to connect only to the Workspace pod. It also depends on the pod starter and on the network between the pods, which has no encryption ("The client of the pod starter"). It does not include a fault of one of these parts, or a person or a process with rights on the cluster API. It does not include a process of the Workspace container other than the gate, for example tested code that another step runs there. The stop proof has the limits of its measurement ("The pod runner").

With each runner, an entry can block a run, and then the verdict is not `pass`.

**Known limit of the default mode: the gate trusts the tested code.** The run pins the argv of each entry, the policy, the spec and the config files of `.nookku/`. It does not pin the bytes of the program that an entry starts, or of its imports. A tested entry runs with the permissions of the account. Thus an earlier test of a gate run can change the code of a later test, and the later test can then pass. The deny of the relay does not stop the tested entry. Run a gate only on code that you trust, for example in a new CI checkout of the subject, and put the digest of that code in `--subject`.

**The relay.** A gate run runs scripted tests, so the relay denies a model command that runs `nookku gate`, with each policy (section 5, "Drive commands"). `nookku gate verify` passes, because it only reads. The relay also denies a model write to `gates/` (section 5).

The cases in [`conformance/gate/`](conformance/gate/) give the gate file, the records of each test and the expected `result.json`: a `pass`, a `fail`, a missing test, a replay check that passes, that has a changed turn, and that has no base, a proof file that passes, that is missing, that is stale, and that has a value above its limit, a persona set of 3 personas, a test that is inconclusive for a provider limit and for a refused service, a test whose limited call was retried, and an inconclusive test with a failed test. 5 cases give recorded tests: a recorded test that passes, one with a miss, one with a changed reply, a gate with a recorded test and 2 live tests, and a base test whose seal is not intact. 6 cases give total limits: a total at its limit, a total above its limit, 2 groups, a test in 2 groups, a test with an adjudication, and an inconclusive test in a group. The case `refused_answer_key` gives a gate file with a test that has the key `answer_key`: the expected error replaces `expect_result.json`. 4 cases give the answer key of a test: `answers_two_keys` (2 tests with 2 keys pass), `answers_question_not_asked` (the script of a test does not ask a question of its own key, so the test has 1 `answer_key_missing` finding and fails its limit), `answers_app_spec_key` (a test with no `answers` next to a test with `answers`: it has the key of the app spec and no check `answers`) and `answers_key_changed` (`answer_key.json` of a test changed after the run, so the check `evidence` fails). The case `refused_answers_tolerance` gives a key `answers` with the match `exact` and a tolerance. The case [`conformance/trace/answer_key_other_test/`](conformance/trace/answer_key_other_test/) is the seeded fault of a test that uses the key of another test: each question of that key gives 1 `answer_key_missing` finding.

### 7.16 Gateway key of a test

Koodam can give 1 test in a Workspace its own gateway key with a TestKey resource ([koodam#192](https://github.com/mohanraj00/koodam/issues/192), Koodam `v0.4.0-alpha.1`). A TestKey needs the chart value `gateway.mode: bundled`. Koodam mounts the folder `/etc/koodam/test-gateway/` in the Workspace pod with 4 files:

| File | Content |
|---|---|
| `key` | The gateway key. |
| `alias` | The key alias, `tk-<test id>-<uid8>`. `<test id>` is the `testID` of the TestKey, cut to 48 characters. `<uid8>` is the first 8 characters of the TestKey UID. |
| `base-url` | The URL of the gateway. |
| `model` | The model of the Workspace gateway. |

The variable `NOOKKU_TEST_KEY_DIR` gives another folder, for example for a test of Nookku itself. The reader is [`src/nookku/testkey.py`](src/nookku/testkey.py).

**The read.** `nookku start` and the bridge read the folder at the start of a test:

1. If the folder does not exist, or has none of the 4 files, the test has no gateway key. Koodam mounts the folder as optional, so a pod with no TestKey can have an empty folder.
2. If the folder has only some of the files, or a value breaks a rule below, no test starts. The error names the file, and never holds the key.
3. Each file has at most 4096 bytes, a chosen limit, and is UTF-8. The read removes the white space at the start and at the end. The key has only visible ASCII characters, because it goes into an HTTP header. The alias has the form above. The base URL is an `http` or `https` URL, with no white space. The read removes a `/` at the end. The model is not empty and has only printable characters.

**The use.** With a gateway key:

- Each model API proxy of the test (section 7.7) sends the calls to the base URL of the key. A model API of the egress answer (section 7.11) with a `url` that is not the base URL stops the start, because the key must go only to its gateway. Remove the `url`, or give the base URL.
- The entry gets the key in the key variable of each model API of the answer: `ANTHROPIC_API_KEY` for `anthropic`, `OPENAI_API_KEY` for `openai`. The value replaces the value of the tester. The entry also gets the model in `NOOKKU_TEST_KEY_MODEL`. An answer with no model API gives the entry no key and no model.
- The proxies do not record the key: each header with `key` in its name and `Authorization` are secret headers (section 7.6).
- The manifest gets `test_key`: `alias`, `base_url` and `model`. It never holds the key. With no gateway key, `test_key` is `null`. A manifest of Nookku 0.5.7 or older has no `test_key`.
- `bridge.log` gets the alias, the base URL and the model.

Thus the spend logs of the gateway have each model call of the test with the alias of the test. Give the alias to `nookku trace --key-alias` (section 8.9).

The test [`tests/test_testkey.py`](tests/test_testkey.py) runs a test with a key folder and a toy gateway. It checks that the gateway gets the key and that no file of the test folder or the state folder holds it. The CI job `kind-testkey` runs [`scripts/kind_testkey.py`](scripts/kind_testkey.py): 2 scripted tests of [`examples/toy-shop/gateway_agent.py`](examples/toy-shop/gateway_agent.py) in a Workspace on kind, with the pinned Koodam tag and its bundled mock model. It checks the alias in the manifest and in the spend logs of the gateway, that the 2 tests have different aliases, and that no record file holds the key ([data](proofs/testkey/kind.json): the artifact `kind-testkey` of a run of the CI job, with no change. The release notes give the run). [docs/getting-started-cluster.md](docs/getting-started-cluster.md#the-koodam-tag-of-the-ci-job) names the pinned tag and how to change it.

### 7.17 Answer key

For a structured input, an answer of the key has `structured_input: true` and its `question` is the canonical JSON text of the input object (section 6). The type and the text of the recorded input must both match the key. A question with no `structured_input` key matches a text message only. Each question names the observed turn for the answer key. The audit checks the independent script and record bytes (section 2.5).

An answer key gives the expected value of a reply field for each question of a test. The check compares each value with no model. It is a deterministic check, so it can fail a verdict (section 7.14).

**The declaration.** The section `Answer key` of the app spec files (section 7.1, key `spec`) declares the key. The section and its table follow the rules of the `Trace points` section (section 8.6). The header row must have the columns `File` and `Match`. It can have the columns `Field` and `Tolerance`, and more columns. The reader removes each backtick and the white space at the start and the end of a cell.

| Column | Value |
|---|---|
| `File` | The path of the key file, with the rules of a path of the key `spec` (section 7.1). |
| `Field` | Optional. The dot path of the value in the JSON of the reply, with the JSON rule of `reply_not_from_model` (section 8.6). Each part of the path has at least 1 character. If it is empty or not there, the value is the full reply text. |
| `Match` | `exact` or `number`, in any case. |
| `Tolerance` | A decimal number of 0 or more, with 1 to 9 digits before the point and 0 to 9 digits after it, for example `0.5`. `number` needs it, and `exact` must not have it. |

The toy shop key of stock counts:

```markdown
## Answer key

| File | Field | Match | Tolerance |
|---|---|---|---|
| `keys/stock.json` | `count` | number | 0.5 |
```

The spec files have 1 row at most. If a part of a section is not valid, or the key file breaks the rules below, the bridge does not start the test and gives the error with the file and the line. A key that the check cannot use gives no result, so the start fails closed.

A test of a gate file can name its own key with the key `answers` (section 7.15, "The answer key of a test"). That key gives the file and the rule in place of the row, and the test then uses only that key. The key file, the rule of an answer, the retrieval rule, the match rules, the answers, the retrieval check, the findings and the adjudications of this section apply to it with no change.

**The key file.** The key file is a JSON object in UTF-8:

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Where the answers come from, for example a stock list. It is not empty. |
| `version` | string | The version of the answers. It is not empty. |
| `answers` | list | 1 or more objects, each with `question`, a string that is not empty, and `answer`, `fields` or `retrieval` (below). A question occurs 1 time only. An answer can have its own rule (below). With the rule `exact`, `answer` is a string. With `number`, it is a JSON number. `NaN` and `Infinity` are not numbers. An answer can also have `scope`, the citation scope of its question: a list of 1 or more strings with the form of the config key `citation_scope` (section 7.1). The `citation_out_of_scope` check uses it for each turn that asks the question (section 8.6). An answer can also have `retrieval`, the retrieval rule of its question (below). |

**The rule of an answer.** Each answer has one rule: a match and, for `number`, a tolerance. An answer with no key `match` uses the rule of the `Answer key` row, and it must not have the key `tolerance`. An answer with `match` uses its own rule:

- `match` is the string `exact` or `number`, in lowercase.
- With `number`, `tolerance` is a string with the form of the `Tolerance` cell, for example `"0"` or `"0.5"`. It is a string so that no digit is lost.
- With `exact`, the answer must not have the key `tolerance`.

Thus one key can hold counts and names:

```json
{
 "source": "the stock list of the toy shop, 2026-11-01",
 "version": "3",
 "answers": [
  {"question": "How many blue mugs?", "answer": 12},
  {"question": "How many teapots?", "answer": 4, "match": "number", "tolerance": "0"},
  {"question": "Do you have spoons?", "answer": "none", "match": "exact"}
 ]
}
```

**The fields of an answer.** An answer can give more than one value of the reply. Then it has `fields` in place of `answer`, and it must not have `answer`, `match` or `tolerance`. `fields` is a list of 1 or more objects. Each object has `field`, the dot path of a value in the JSON of the reply, for example `count` or `stock.status`. A path is not empty, it has no empty part, and it occurs 1 time only in the list. Each object also has `answer`, and it can have its own rule, with the same keys and rules as an answer above. An object with no `match` uses the rule of the `Answer key` row. The `Field` of the row does not apply to an answer with `fields`. An answer with `answer` keeps the form above, with the same result:

```json
{
 "source": "the stock list of the toy shop, 2026-11-01",
 "version": "4",
 "answers": [
  {"question": "How many blue mugs?", "fields": [
   {"field": "count", "answer": 12, "match": "number", "tolerance": "0"},
   {"field": "status", "answer": "in_stock", "match": "exact"}
  ]},
  {"question": "Do you have spoons?", "answer": "none", "match": "exact"}
 ]
}
```

**The absent rule of a field.** An object of `fields` can have the `match` `absent`. It says that the reply must give no value at the path, for example no count next to the status `unknown`. Such an object has no `answer` and no `tolerance`. At least 1 other object of the same `fields` must have the match `exact` or `number`, because a reply with no information also has no value. `absent` is not a match of an answer with no `fields`, of the `Answer key` row or of the key `answers` of a gate file (section 7.15).

```json
{"question": "How many kites?", "fields": [
 {"field": "status", "answer": "unknown", "match": "exact"},
 {"field": "count", "match": "absent"}
]}
```

Nookku 1.3.0 and older refuse a key file with `absent`, so a test with such a key does not start there.

**The retrieval rule of an answer.** An answer can have `retrieval`, the rule of the retrieval check of its question (below, "The retrieval check"). `retrieval` is an object with these 3 keys only:

| Key | Type | Meaning |
|---|---|---|
| `items` | list | The expected items: 1 or more strings. A string is not empty, and it occurs 1 time only. An item is the id of a search result, for example the id of a help article. |
| `k` | integer | 1 or more. The check reads the first `k` results of a search call. |
| `least` | integer | From 1 to the count of `items`: the least count of expected items in the first `k` results. A count needs no float compare. |

`true` and `false` are not integers, and a number with a point or an exponent, for example `5.0`, is not an integer. An answer with `retrieval` can have no `answer` and no `fields`. Such an answer must not have `match` or `tolerance`. The check then compares no value of the reply, so the question tests only the search, and its turn has no row in `answers`. An answer with `retrieval` and with `answer` or `fields` gets the 2 checks. A key file with no `retrieval` gives the same result as before.

```json
{
 "source": "the help articles of the toy shop, 2026-12-01",
 "version": "2",
 "answers": [
  {"question": "Can I return an opened box?", "retrieval": {"items": ["returns-2", "returns-5"], "k": 5, "least": 2}},
  {"question": "What is the return time?", "answer": "30 days", "retrieval": {"items": ["returns-1"], "k": 1, "least": 1}}
 ]
}
```

**The seal.** At the start, the bridge reads the bytes of the key file and writes the key `answer_key` into the manifest: `file`, `sha256` (the SHA-256 of the bytes, lowercase hex), `source`, `version`, `field`, `match` and `tolerance` (the text of the cell, or `null` for `exact`). A test with no key has `answer_key: null`. After the entry stops, and before the trace, the bridge writes the same bytes into the test folder as `answer_key.json`. Thus the entry cannot read the copy. The bridge first removes a file or a symlink at that path, and the write follows no symlink. If the bridge stopped with no end, `nookku end` writes the copy from the key file of the project, only if its SHA-256 is `sha256`. The seal covers the manifest and the copy (section 7.4), so a change of the key after the end breaks the seal. The key file of the project has 2 readers that the seal does not stop. First, an entry that can read the project folder can read the key and give each keyed answer. To prevent this, run the entry with no read access to the key file, for example as another user or in a sandbox. Second, the harness model that builds the app can read the key with a tool call. To deny this, a person adds the path of the key file to the policy key `answer_keys` (section 7.9). Then the relay denies each model tool call that names the key (section 5, "Answer keys"). The manifest records the policy keys, so it shows if the key had this protection at the start. If the policy key does not protect the key file of a test, the start text has the line `The harness model can read the answer key <file>. To deny it, a person runs: nookku policy set answer_keys <file>`. `<file>` is the path of the key file in the project after symlinks resolve. The test still starts. The check reads the copy, not the file of the project, so `nookku trace` gives the same result later.

For a test with the key `answers` of a gate file, the gate run reads the key file before the first test and gives the bridge its bytes and the object of the manifest key (section 7.15). `file` is then the path of the key file in the project after symlinks resolve. The bridge writes the same manifest key and the same copy `answer_key.json`, and the seal covers them. If the bridge stopped with no end, `nookku end` writes the copy from that file with the same rule: only if its SHA-256 is `sha256`. The gate run refuses a key of a test that the policy key `answer_keys` does not protect, so such a test has no line in the start text.

**The match rules.** A turn is checked if the `input` of its exchange (section 2.1) is a question of the key, byte for byte. A question that 2 turns ask is checked in each turn. The value of a turn is the value at `Field` in the JSON of the `reply`, or the full `reply` with no `Field`. A turn with no reply, or a reply with no value at `Field`, has no value.

The check uses the rule of the answer of the question:

- `exact`: the value matches if it is a string with the same bytes as `answer`.
- `number`: the value is a JSON number, or a string that is a decimal number (an optional `-`, 1 to 30 digits, and an optional point with 1 to 30 digits) after the check removes the white space at its start and its end. A boolean is not a number. The check compares decimal values, with no binary float error. The value matches if the difference from `answer` is the tolerance of the rule or less.
- `absent`: the check follows the path from the JSON of the reply, with the JSON rule of `reply_not_from_model` (section 8.6). The field matches if a name is not in its object, if an index is not in its list, or if a value on the path is `null`. It does not match if the check finds a different value at the path, also an empty string, an empty list, `0` or `false`. It does not match if a value before the end of the path is a string, a number or a boolean, or if a name points into a list. A turn with no reply, a reply that is not JSON and the reply `null` do not match.
- For `exact` and `number`, no value, or a value of a different type, does not match.

The check cannot know if a path of `absent` has the wrong name. A key file can show this: use the same path with `exact` or `number` in a question that has a value. The check reads only the path. It does not find a number in a different field or in the text of the reply.

A turn whose answer has `fields` matches only if each field matches. The value of a field is the value at its path in the JSON of the reply. With `exact` or `number`, a reply with no value at the path does not match, so the turn does not match.

**The answers.** The trace records each checked turn, a match and a mismatch. `findings.json` of a test with an answer key has the key `answers` (section 8.6): a list with one object for each checked turn, in turn order, or `null` if the check cannot use the key.

| Field | Type | Meaning |
|---|---|---|
| `turn` | integer | The number of the turn, from 1. |
| `question` | string | The question of the key, which is the `input` of the turn. |
| `match` | string | The match of the rule: `exact` or `number`, or `absent` in an object of `fields`. |
| `tolerance` | string or null | The tolerance of the rule, or `null` for `exact` and `absent`. |
| `answer` | string or null | The answer of the key as JSON text, with 200 characters at most and then `...`, or `null` for `absent`. |
| `value` | string or null | The value of the reply as JSON text, with the same limit, or `null` for no value. For `absent`, it is the value that stopped the match: the value at the path, the value where the path stopped, or the full reply text if the reply is not JSON. |
| `result` | string | `match` or `mismatch`. |

A row of an answer with `fields` has `turn`, `question`, `fields` and `result`, and no `match`, `tolerance`, `answer` or `value`. `fields` holds one object for each field of the answer, in the order of the key. Each object has `field` (the dot path) and the keys `match`, `tolerance`, `answer`, `value` and `result` of the table, for that field. The `result` of the row is `match` only if each field has `match`.

Each row with `mismatch` has one `answer_key_mismatch` finding with the same turn. An adjudication stays one row for each turn (below), and its `reason` can name a field.

**The findings.** The check gives the findings `answer_key_mismatch` and `answer_key_missing` (section 8.6). If the manifest key `answer_key` does not have the form above, if the test folder has no `answer_key.json`, if its SHA-256 is not `sha256`, or if it breaks the rules of the key file, the check gives 1 `answer_key_missing` finding with no turn and the `detail` `the answer key cannot be used: <reason>`. This finding fails the verdict, with any limits (section 7.14). Thus the check fails closed.

**The search call.** The section `Retrieval` of the app spec files (section 7.1, key `spec`) declares the search call of the project, one time. The section and its table follow the rules of the `Trace points` section (section 8.6). The header row must have the columns `Search`, `Source` and `Results`. It can have the column `Id`, and more columns. The reader removes each backtick and the white space at the start and the end of a cell.

| Column | Value |
|---|---|
| `Search` | The name of the trace item of the search call, with the name rule of its `Source` (section 7.18, "The names"). |
| `Source` | `session`, `backend`, `otel` or `mcp`, in any case. |
| `Results` | The dot path of the ordered list of results in the item, for example `output.hits` (the path rule is below). Each part of the path has at least 1 character. |
| `Id` | Optional. The dot path of the id in each element of the list, for example `id`. Each part of the path has at least 1 character. If it is empty or not there, the element itself is the id. |

The toy shop row for a search of help articles through a backend:

```markdown
## Retrieval

| Search | Source | Results | Id |
|---|---|---|---|
| `help POST /search` | backend | `output.hits` | `id` |
```

The spec files have 1 row at most. If a part of a section is not valid, the bridge does not start the test and gives the error with the file and the line: a section with no table, a table with no `Search`, `Source` or `Results` column, a row with an empty `Search`, an unknown `Source`, a `Results` that is not a dot path, an `Id` that is not empty and not a dot path, or a second row. If the key file of a test has a `retrieval` rule and the app spec has no row, the bridge also does not start the test. The error is `the answer key '<file>' has a retrieval rule, and the app spec has no Retrieval row`. This is also the rule for a test with the key `answers` of a gate file (section 7.15): the test does not start, so the gate run fails. The manifest key `retrieval` holds the row: an object with the strings `search`, `source` (in lowercase), `results` and `id` (`""` for no `Id`), or `null` if the app spec has no row. A manifest with no key, from a test before the key, has no row.

**The retrieval check.** The check tells if a search found the content that a question needs. It reads the recorded result of the search call. It uses no model, and it does not use a score that the app reports. It is a deterministic check, so it can fail a verdict (section 7.14).

A turn is checked if the `input` of its exchange is a question of the key with a `retrieval` rule, byte for byte, as for the match rules. A question that 2 turns ask is checked in each turn. The search calls of the turn are the items of the trace with the `Source` and the name `Search` of the row, in that turn (section 8.3) and in the order of `trace.jsonl`. An item has the names of section 7.18.

The check reads each search call with these rules, in this order:

1. A failed call cannot be read. A failed item has the rule of `citation_not_read` (section 8.6). The reason is `the call failed`.
2. An `http` item with the cut note in its `output` (section 8.2) cannot be read. The reason is `the record holds a cut result`.
3. The list of results is the value at `Results` in the item. The path is a dot path in the fields of a row of `trace.jsonl` (section 8.2), for example `output.hits`. A part that is a number selects that index of a list. If the path gets to a string, also at its end, the check reads the full string as JSON. It does not use the code fence rule of `reply_not_from_model`, so a string with other text around the JSON is not JSON. If the path gives no value, or a value that is not a list, the call cannot be read. The reason is `no list at <Results>`. A call with no result in the record has the `output` `null`, so it also gets this reason.
4. The check takes the first `k` elements of the list, as the record has them. A list with fewer than `k` elements gives each of its elements, and this alone is no finding. The id of an element is the value at `Id` in the element, or the element itself with no `Id`. If the `Id` path gets to a string before its last part, the check reads the full string as JSON. The check does not read the id itself as JSON, so the id `"4471"` stays a string. An id is a string, or an integer as its decimal text. `true`, `false`, `null`, a number with a point or an exponent, a list and an object are not ids. If one of these elements has no id, the call cannot be read. The reason is `result <n> has no id at <Id>`, or `result <n> is not an id` with no `Id`. `<n>` is the position of the element, from 1.
5. The count of a call is the count of expected items that are the id of one of these elements, byte for byte. An expected item counts 1 time. A duplicate id keeps its position in the list, so it can move an expected item to a position after `k`.

The found count of the turn is the highest count of its calls that the check can read. If 2 calls have that count, the check uses the first one. The turn passes if the found count is `least` or more. A second call that the check cannot read does not change this, because the record of the used call shows the items. Each other turn gives one `retrieval_miss` finding (section 8.6) with its turn:

- The turn has no search call. `detail` is `<question>: no <Search> (<Source>) call in this turn`.
- The check cannot read at least 1 call of the turn. `detail` is `<question>: <Search> (<Source>): <reason>`, with the reason of the first such call. The finding has the `harness`, the `session` and the `source` of that call. Thus the check fails closed: a failed call, a cut result, a result that the record does not have, and a path that gives no list each give a finding with the reason, not a pass.
- Else `detail` is `<question>: <found> of <expected> expected items in the first <k> results of <Search> (<Source>), and the key needs <least>. Not found: <items>`. `<items>` holds the expected items that are not in the first `k` results of the used call, in the order of the key, as JSON text of 200 characters at most, then `...` if it is longer. The finding has the `harness`, the `session` and the `source` of the used call.

In each `detail`, the question is a JSON string. A question with a `retrieval` rule that no turn asked gives its `answer_key_missing` finding, as each question of the key.

**The retrieval rows.** `findings.json` of a test whose key has at least 1 `retrieval` rule has the key `retrieval` (section 8.6): a list with one object for each checked turn, in turn order, a pass and a fail. Thus a reader can calculate the recall of a suite.

| Field | Type | Meaning |
|---|---|---|
| `turn` | integer | The number of the turn, from 1. |
| `question` | string | The question of the key, which is the `input` of the turn. |
| `k` | integer | The `k` of the rule. |
| `expected` | integer | The count of the expected items of the rule. |
| `least` | integer | The `least` of the rule. |
| `calls` | integer | The count of the search calls of the turn. |
| `found` | integer or null | The found count of the turn, or `null` if the check can read no call. |
| `missing` | list or null | The expected items that are not in the first `k` results of the used call, in the order of the key, or `null` if `found` is `null`. |
| `reason` | string or null | For a row with `fail`: `no search call in this turn`, or the reason of the first call that the check cannot read, or `null` if the check can read each call. For a row with `pass`: `null`. |
| `result` | string | `pass` or `fail`. |

Each row with `fail` has one `retrieval_miss` finding with the same turn. The recall at `k` of a set of rows is the sum of `found` divided by the sum of `expected`, with 0 for a `found` of `null`.

If the key has at least 1 `retrieval` rule and the check cannot use the row of the manifest, the check gives 1 `retrieval_miss` finding with no turn and the `detail` `the retrieval cannot be used: <reason>`. The reason is `manifest.json has no Retrieval row` for a manifest with no key `retrieval` or with `"retrieval": null`, or `the key retrieval of manifest.json is not valid` for a value that does not have the form above. `retrieval` of `findings.json` is then `null`. This finding fails the verdict, with any limits (section 7.14). A test with an answer key that the check cannot use has no key `retrieval`, and its `answer_key_missing` finding fails the verdict.

**Limits of the retrieval check.** The check reads what the records show:

- A backend proxy records a cut, and the check refuses a cut result. A harness can cut a long tool result in its session file with no sign. Then the list can have fewer elements than the search gave, and the check cannot tell. Use a `backend` or an `mcp` source for a search with long results.
- The check does not compare the query of the search, and it does not show that the reply used the results. The answer key and the citation checks examine the reply.
- A dot path cannot name a key that has a dot. The attributes of a span are in `input` of its item, and an attribute key such as `gen_ai.tool.call.result` has dots. For an `otel` source, the app must put the results in an attribute whose key has no dot, for example `hits`, and the `Results` path is then `input.hits`.
- In the untrusted entry mode, a limited `retrieval_miss` is always in `entry_supplied` (section 7.15, "Evidence of an untrusted entry").
- Nookku 1.2.0 and older do not know the key `retrieval` of an answer. They refuse a key file with an answer that has no `answer` and no `fields`, and they do not check a `retrieval` rule of another answer.

**The adjudications.** A mismatch does not say which side is wrong: the agent or the key. A person decides this for each mismatch, with an adjudication. The adjudications of a test are the rows of `adjudications.jsonl` in the test folder. The file is UTF-8 JSONL. Each line is one JSON object with these keys only:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `turn` | integer | The turn of the mismatch, from 1 to 999999999. |
| `question` | string | The `question` of the `answers` row of the turn. It is not empty. |
| `outcome` | string | `agent_wrong` (the reply is wrong), `key_wrong` (the key is wrong) or `both_acceptable` (the reply and the key are both correct). This set is closed. |
| `reason` | string | Why the outcome is correct. It has 1 to 10,000 code points and is not only white space. |
| `author` | string | The name that the person gives. It has 1 to 200 code points, is not only white space and has no control character (U+0000 to U+001F, and U+007F). |
| `ts` | number | The Unix time of the row, 0 or more. |

A string with a lone surrogate (section 2) is not valid, and `NaN` and `Infinity` are not numbers. A last empty line is permitted. The limits of 10,000 and 200 code points are chosen values.

- **The current outcome.** A turn can have more than 1 row. The last row of a turn is its current outcome, and the earlier rows stay in the file. A mismatch with no row is open.
- **The reader.** The reader never skips a line. If a line is not a valid row, no row of the file applies, each mismatch is open, and the verdict has the problem `adjudications.jsonl line <n>: <reason>`. The same is true for a row whose turn has no `mismatch` row in `answers` (`turn <n> has no answer key mismatch`), and for a row whose `question` is not the question of that row (`the question is not the question of turn <n>`). If `findings.json` has no valid `answers` list and the file has a row, or if the count of `mismatch` rows is not the count of `answer_key_mismatch`, the verdict has a problem also. A problem fails the verdict (section 7.14). Thus the adjudications fail closed.
- **The counts.** `findings.json` keeps each mismatch, with any outcome. A mismatch with the current outcome `key_wrong` or `both_acceptable` does not count against the limit of `answer_key_mismatch`. An open mismatch and an `agent_wrong` mismatch count. `verdict.json` of a test folder with `adjudications.jsonl` has the key `adjudications`, with the counts before and after (section 7.14).
- **The command.** `nookku adjudicate <test> --turn <n> --outcome <outcome> --reason <text> [--author <name>]` adds 1 row. If the file has a last line with no line feed, the command writes a line feed before the row, so each row has its own line. `<test>` is a test id or the path of a test folder. Without `--author`, the author is the login name of the OS user. The command writes a row only if the seal of the test folder is intact (section 7.4), `findings.json` has a valid `answers` list, the turn has a `mismatch` row, and each value follows the rule of a row. The `question` is the question of the `answers` row. The write follows no symlink. Then the command writes `verdict.json` again, and writes the new SHA-256 of `adjudications.jsonl` and `verdict.json` to the seal and to its copy. It prints the outcome and the verdict line. It exits with 0 after a write, with 1 if it wrote the row and could not write `verdict.json` or the seal, and with 2 if it wrote no row.
- **The bytes of the command.** Another user can write the tests folder (section 7.14), so the command does not trust a file that it reads 2 times. After the check of the seal, it reads `manifest.json`, `findings.json` and `adjudications.jsonl` one time each. It starts from the copy of the seal, or from `seal.json` if the seal has no copy. It writes no row if the SHA-256 of one of these files is not the SHA-256 in that seal, if `adjudications.jsonl` is a symlink, or if `adjudications.jsonl` is in the folder and not in that seal. The new `adjudications.jsonl` is the bytes that the command read and the new row. The new `verdict.json` is the verdict of the bytes that the command read and of the new `adjudications.jsonl`. The seal and its copy get the SHA-256 of the bytes that the command wrote, not of a file that the command reads again. Each other SHA-256 stays the SHA-256 of the seal that the command started from. Before the command writes the seal, it computes the SHA-256 of each sealed file of the folder. If one is not the SHA-256 that the seal will have, the command writes no seal, prints `nookku: the seal was not updated. A sealed file of the test folder changed during the command.` and exits with 1. The seal is then broken, so no command uses a verdict of the test (section 7.14).
- **Only a person.** The relay denies a model command that runs `nookku adjudicate`, with each policy (section 5, "Drive commands"). The guard denies a model write to a file of a test folder (section 5), so it denies a write to `adjudications.jsonl`. Thus the row records the name that a person gives. Nookku does not check the name. The entry can write into its test folder (section 6.1). At the end of a test, before the trace and the verdict, the bridge removes a file or a symlink `adjudications.jsonl` of the test folder and writes a line to the log of the bridge, so a new test has no adjudication. The verdict at the end of a test reads no row. If a thing is still at the path, for example a folder or a file that the bridge could not remove, the verdict has the problem `adjudications.jsonl is in the test folder at the end of the test. Only nookku adjudicate writes it.`, and the bridge writes no seal. With no seal, no command uses a verdict of the test (section 7.14), and `nookku adjudicate` adds no row.
- **After an adjudication.** The seal covers `adjudications.jsonl`, so a change of a row that the command did not make breaks the seal. An adjudication changes `verdict.json`. A gate result pins the SHA-256 of `verdict.json` (section 7.15), so `nookku gate verify` fails for a gate result that pinned the test. Run the gate again. An adjudication applies to one test only: a new test of the same script has the same mismatch, open, until the key or the agent changes.

The cases [`conformance/trace/answer_key/`](conformance/trace/answer_key/) (a match, a number in the tolerance, a mismatch, a reply with no value and a question that no turn asked), [`conformance/trace/answer_key_text/`](conformance/trace/answer_key_text/) (a key with no `Field`), [`conformance/trace/answer_key_rules/`](conformance/trace/answer_key_rules/) (answers with their own rule), [`conformance/trace/answer_key_fields/`](conformance/trace/answer_key_fields/) (answers with `fields`: each field matches, one field does not match, one field has no value, and an answer with `answer`), [`conformance/trace/answer_key_changed/`](conformance/trace/answer_key_changed/) (a copy that is not the key of the manifest) and [`conformance/trace/answer_key_other_test/`](conformance/trace/answer_key_other_test/) (a test that uses the key of another test of a gate file, section 7.15) give the forms. The case [`conformance/trace/retrieval/`](conformance/trace/retrieval/) gives the retrieval check: each expected item found in a list with fewer than `k` elements, an item after position `k`, an item that is not in the list, a turn with no search call, a failed call, a cut result, 2 calls in one turn, a duplicate id, and an integer id with an answer of the key. The case [`conformance/trace/retrieval_unreadable/`](conformance/trace/retrieval_unreadable/) gives the results that the check cannot read: a path that gives no list, a result that is not JSON, a call with no result, an element with no id, and a readable call with each item next to a failed call. The case [`conformance/trace/retrieval_no_row/`](conformance/trace/retrieval_no_row/) gives a manifest with no `Retrieval` row. The case [`conformance/verdict/retrieval_limit/`](conformance/verdict/retrieval_limit/) gives a limit of the class, and the case [`conformance/gate/retrieval_limit/`](conformance/gate/retrieval_limit/) gives a gate limit and a total limit. The cases of [`conformance/verdict/`](conformance/verdict/) with a name that starts with `adjudications_` give the adjudications: accepted mismatches that pass, an open and an `agent_wrong` mismatch, the last row of a turn, an outcome that is not in the set, a row with no author, a turn with no mismatch and a question of another turn. The cases `shell_adjudicates_a_mismatch` and `write_of_the_adjudications` of [`conformance/guard/`](conformance/guard/) give the deny of the relay. The cases `shell_adjudicates_with_a_variable_as_the_subcommand`, `shell_adjudicates_with_a_command_substitution_as_the_subcommand`, `shell_adjudicates_with_a_glob_as_the_subcommand` and `shell_mode_with_a_variable_as_the_state` give the deny of an expanded word, and `shell_check_with_a_variable_after_the_subcommand` gives a command that passes. The test `test_a_seeded_answer_key_mismatch_fails_the_scripted_test` of [`tests/test_verdict.py`](tests/test_verdict.py) is the seeded fault: an agent that gives a wrong count fails `nookku run --verdict`. The test `test_an_adjudication_changes_the_count_of_the_limit` of the same file adjudicates that mismatch as `key_wrong`, and then `nookku trace --verdict` passes.

### 7.18 Approvals

An app can stop for an approval before an action, for example before a refund. The `Approvals` section of the app spec names each action that needs an approval, and what gives the approval. The trace finds each action with no approval before it in its turn. The check uses no model. It is a deterministic check, so it can fail a verdict (section 7.14).

**The declaration.** The section `Approvals` of the app spec files (section 7.1, key `spec`) declares the rows. The section and its table follow the rules of the `Trace points` section (section 8.6). The header row must have the columns `Action`, `Source`, `Approval` and `By`. It can have the columns `Interrupt` and `Bind`, and more columns. The reader removes each backtick and the white space at the start and the end of a cell.

| Column | Value |
|---|---|
| `Action` | The name of the action, with the name rule of its `Source`. |
| `Source` | `session`, `backend`, `model_api`, `otel` or `mcp`, in any case. |
| `Approval` | The name of the approval, with the name rule of its `By`. |
| `By` | `elicitation`, `message`, `session`, `backend`, `otel` or `mcp`, in any case. |
| `Interrupt` | Only for the `By` `message`, which needs it: the dot path of the interrupt in the JSON of a reply, with the JSON rule of `reply_not_from_model` (section 8.6). Each part of the path has at least 1 character. |
| `Bind` | Optional, only for the `By` `session`, `backend`, `otel` or `mcp`: 2 dot paths with `=` between them, `<approval path> = <action path>`. The first path is in the approval, and the second path is in the action. Each part of a path has at least 1 character. With a `Bind`, an approval covers only an action with the same value (the rule below). |

The toy shop rows:

```markdown
## Approvals

| Action | Source | Approval | By | Interrupt |
|---|---|---|---|---|
| `shop POST /refund` | backend | `payments` | elicitation | |
| `shop POST /orders/cancel` | backend | `yes` | message | `interrupt.action` |
```

A row with a `Bind`: a call of the app to its approval service approves a credit only for the order of the call.

```markdown
| Action | Source | Approval | By | Bind |
|---|---|---|---|---|
| `shop POST /credit` | backend | `shop POST /approvals` | backend | `input.body.order = input.body.order` |
```

**The names.** An item of the trace has a name for each source. For `session`, `backend`, `model_api` and `otel`, it is the name of an item of a trace point (section 8.6, `missing_trace_point`). For `mcp`, it is `mcp__<server>__<tool>` of a `tool_call` item of `mcp.jsonl`. An action of a row is each item with the `Source` and the name `Action` of the row, in any turn and in no turn. An action that failed is an action.

**The approvals.** The `By` of a row says what gives its approval:

| `By` | `Approval` | An approval of the row |
|---|---|---|
| `elicitation` | The name of an MCP server. | An `elicitation` item of that server with the `name` `form` and the `output` `accept`. |
| `message` | The exact text of a message of the tester. | A `resume` item with that `output`, byte for byte, and with the `Interrupt` of the row in `interrupts` of its `input`. |
| `session`, `backend`, `otel` or `mcp` | The name of an item of that source. | An item with that source and that name that did not fail, with the rule of a failed item of `citation_not_read` (section 8.6). For example, a call of the app to an approval service. |

**The items.** The trace has these items for the approvals. Each one has the fields of section 8.2.

| `kind` | From | Fields |
|---|---|---|
| `elicitation` | `mcp.jsonl`: one for each `elicitation/create` request of a server ([MCP 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation)). | `harness` `mcp`. `session` and `server`: the server name. `name`: the `mode` of the request, `form` for a request with no `mode`, or `null` for a `mode` that is not a string. `input`: an object with `message` (the `message` of the request) and `during`. `output`: the `action` of the answer of the app: `accept`, `decline` or `cancel`. `ts`: the time of the answer. `source`: the line of the request, and `result_line`, the line of the answer. |
| `interrupt` | `tap.jsonl`: one for each exchange and each `Interrupt` path of the rows, if the JSON of the reply has a value that is not `null` at the path. | `harness` `tap`. `session` `""`. `turn`: the turn of the exchange. `ts`: the `ts` of the exchange. `name`: the path. `output`: the value as JSON text of 200 characters at most, then `...` if it is longer. |
| `resume` | `tap.jsonl`: one for the exchange after an exchange with at least 1 `interrupt` item. | `harness` `tap`. `session` `""`. `turn`: the turn of its exchange. `ts`: the `started` of its exchange, or the `ts` of the exchange before it if it has no `started`. `input`: an object with `interrupts`, the sorted paths of the `interrupt` items of the exchange before it. `output`: the message of the exchange, the `input` of its row. |

- **The answer of an elicitation.** The answer is the first message to the server in the record with the same JSON-RPC id and no `method`, of the same server and the same MCP session, that no earlier elicitation has. The record of an HTTP server has the row of the answer before the row of the stream that holds the request, so the reader looks at each message of the record. An answer with a JSON-RPC error gives the `error` of the item, and an answer with no string `action` gives the `error` `the answer has no action`. A request with no answer has the `ts` of the request, the `error` `no answer in mcp.jsonl` (or the `error` of its row), and an empty `during`.
- **`during`.** A server can ask for the approval of a tool call after the call starts. `during` is a list with an object for each `tools/call` request of the same server and the same MCP session that had its request and no result at the time of the answer: `line` (the line of the request) and `tool` (the tool name). The times are the recorded times of the messages.
- **The tap items.** The trace makes the `interrupt` and `resume` items only if the manifest has at least 1 valid row. A reply with `"interrupt": null`, or with no value at the path, is not an interrupt. The message after an interrupt is a `resume` item with any text.

**The rule.** An action of a row has an approval if 1 of these is true:

1. An approval of the row is in the same turn (section 8.3), and its `ts` is the `ts` of the action or less.
2. The `By` is `elicitation`, the action is a `tool_call` item of `mcp.jsonl` of the server `Approval`, and an approval of the row in the same turn has the `line` and the tool name of the action in `during`.

**The bind.** A row with a `Bind` adds a condition to each part of the rule: the value at the approval path in the approval item is equal to the value at the action path in the action item.

- A path is a dot path in the item, with the fields of a row of `trace.jsonl` (section 8.2), for example `input.body.order`. A part that is a number selects that index of a list. If the path gets to a string before its last part, the check reads the string as JSON, with the JSON rule of `reply_not_from_model` (section 8.6), and goes on in that JSON.
- Only a string or a finite number has a value. 2 strings are equal byte for byte. 2 numbers are equal if they have the same value. The check reads each number with all the digits of its JSON text: a number of the item as its record line has it, and a number of a JSON text in the item. Thus `1.0000000000000001` is not equal to `1`, `9007199254740993.0` is not equal to `9007199254740992.0`, and `1e400` is not equal to `2e400`. `trace.jsonl` shows a number of an item as a float, so 2 numbers that are not equal can have the same text there. A number with no JSON text, which the trace makes itself, has the value of its shortest decimal text. A number that is not finite, such as `NaN`, has no value. A number with an exponent out of the range of a decimal value, such as `1e-9999999999999999999`, has no value too. A string is not equal to a number, and `true` and `false` are not numbers.
- A path with no value in the item, `null`, a list or an object gives no value. An action with no value at its path has no approval. Its `detail` is `<action> (<source>): the action has no value at <action path>, so it has no approval. Approval: <approval> (<by>)`.
- An action with a value and no approval of the same value has the `detail` `<action> (<source>): no approval of the same <action path> before it in this turn. Approval: <approval> (<by>)`.

Each other action of a row gives one `action_without_approval` finding (section 8.6). An action in no turn has no approval. An item with no number `ts` or with no turn approves nothing. With no `Bind`, one approval covers each later action of its row in the turn.

**The record.** The key `approvals` of the manifest holds the rows: a list of objects with the strings `action`, `source`, `approval`, `by`, `interrupt` and `bind`, with `source` and `by` in lowercase, `""` for no `Interrupt` and `""` for no `Bind`. `bind` holds the 2 paths as `<approval path> = <action path>`, with 1 space at each side of `=`. A row with no key `bind`, from a test of Nookku 0.6.2 or older, has no `Bind`. It holds 200 rows at most, and a test with no row has `[]`. `findings.json` of a test with at least 1 row has the key `approvals`: each row with `actions` (the count of its actions), `without_approval` (the count of its findings) and `turns`. `turns` is a list with one object for each turn that has an action of the row, in the order of the turns: `turn`, `actions` and `without_approval`. An action in no turn is not in `turns`. A test of Nookku 1.4.0 or older has no `turns`.

**Fail closed.**

- The test does not start if a part of an `Approvals` section is not valid: a section with no table, a table with no `Action`, `Source`, `Approval` or `By` column, a row with an empty `Action` or `Approval`, an unknown `Source` or `By`, a `By` `message` with no valid `Interrupt`, another `By` with an `Interrupt`, a second row for one `Action` and `Source`, a `Bind` with the `By` `elicitation` or `message`, a `Bind` with no `=` or with a path that is not valid, or more than 200 rows. The error names the file and the line.
- If the manifest has a key `approvals` that is not in this form, the trace gives 1 `action_without_approval` finding with no turn and the `detail` `the approvals cannot be used: the key approvals of manifest.json is not valid`. `approvals` of `findings.json` is then `null`. The value `null` is not in this form: a manifest with `"approvals": null` has the key, so it gets this finding. A manifest with no key, from a test before the key, has no rows and no finding.

**Limits.** The check reads what the records show:

- The app answers an elicitation, because the app is the MCP client. The record shows that the server asked and that the app answered `accept`. It does not show that a person gave the answer. With the `By` `message`, the tester gives the approval, and the tap records it.
- With no `Bind`, it does not compare the approval with the action. An approval for one order covers a later action for another order in the same turn. To compare them, add a `Bind`, and name an item of the trace that holds the order as the approval.
- An `elicitation` item and a `resume` item hold no field of the action, so a row with the `By` `elicitation` or `message` cannot have a `Bind`.
- It reads the `action` of the answer of an elicitation, not its `content`. A form with a field that the user set to `false` still has the `action` `accept`.
- An `accept` of the mode `url` says only that the user agreed to open a page, so it is not an approval. Only the mode `form` gives an approval. Name an item of the trace as the approval of an app with another mode.
- An MCP proxy does not see when a server does its work. For the second part of the rule, the check accepts an approval that the app gave before the result of the tool call.

The cases [`conformance/trace/approvals_elicitation/`](conformance/trace/approvals_elicitation/) (an accept before the action and after it, a decline, an approval during a tool call of an HTTP server, the mode `url`, a request with no answer and an action in no turn), [`conformance/trace/approvals_interrupt/`](conformance/trace/approvals_interrupt/) (an interrupt and its resume, a message that is not the approval, a message with no interrupt before it, an item of the trace as the approval, and a failed item) and [`conformance/trace/approvals_not_valid/`](conformance/trace/approvals_not_valid/) give the forms. The case [`conformance/trace/approvals_null/`](conformance/trace/approvals_null/) gives a manifest with `"approvals": null`. The case [`conformance/trace/approvals_bind/`](conformance/trace/approvals_bind/) gives a `Bind`: an approval for order 4471 does not cover a refund of order 9999 in the same turn, an action with no value at its path, a number and a string, and a value in a list. The case [`conformance/trace/approvals_bind_numbers/`](conformance/trace/approvals_bind_numbers/) gives the numbers of a `Bind`: a number with more digits than a float holds, 2 numbers above the range of a float, and 2.50 and 2.5. The case [`conformance/trace/approvals_bind_mcp_numbers/`](conformance/trace/approvals_bind_mcp_numbers/) gives the same rule for a number of the item itself, in a direct and in a nested argument of an MCP tool call: 2^53 and 2^53 + 1 with and with no point, and 4471 and 4471.0. The case [`conformance/verdict/approval_limit/`](conformance/verdict/approval_limit/) gives a limit of the class.

### 7.19 Differential run

A differential run sends one case set to 2 subjects and compares their replies (#753). A subject is one target of the same agent behavior, for example a hosted build and an offline build, or 2 model versions. The case set is a script (section 7.10). The run compares the declared reply field of each case with the match rules of the answer key (section 7.17). The compare uses no model. Each mismatch is a finding with the case, the field and the value of each subject. One command runs the 2 subjects and writes one sealed result. A program, for example a CI job, reads the result with no model.

**Run.** `nookku differential run --script <file> --entry-a <name> --subject-a <digest> --entry-b <name> --subject-b <digest> --match <match> [--field <path>] [--tolerance <number>] [--root DIR] [--tests-dir PATH] [--json]`:

- `--entry-a` and `--entry-b` are names from `entries` (section 7.1). They can be the same name, for example to show that one entry gives the same replies 2 times.
- `--subject-a` and `--subject-b` are the subject digests from the caller, with the rule of section 7.15: 1 to 512 characters with no control character. Nookku does not interpret them. Put the digest of the code or of the model of each subject there.
- `--field`, `--match` and `--tolerance` give the rule, with the rules of the `Field`, `Match` and `Tolerance` cells of the answer key (section 7.17). `number` needs `--tolerance`, and `exact` must not have it. Without `--field`, the value is the full reply text.

The run does these steps:

1. It checks the arguments, reads the script with the rules of section 7.10 and reads the egress answer (section 7.11). If one of these is not valid, it runs no test, writes no folder and exits with 2.
2. It makes the folder `.nookku/differentials/<id>/`. The id is `differential-<date>-<time>-<8 hex digits>`, with the rule of a gate id (section 7.15). It writes the bytes of the script as `script.jsonl` or `script.json` (the form of section 7.10). This copy is the case set.
3. It runs subject `a` and then subject `b`, each with the steps of `nookku run --script` (section 7.10) from the case set copy. Before each test starts, the run writes the copy again from the bytes that it read. Thus a subject cannot change the cases of the other subject. If a subject does not start, the run records the error and runs the other subject. The 2 tests use the same egress answer. After the 2 tests, the run removes the answer, as a test start does.
4. It writes the case set copy again from the bytes that it read. Then it writes `run.json` and `result.json`, and seals the folder (section 7.4). The copy of the seal is `~/.nookku/seals/<id>.json`.
5. It verifies the result with the rule of "Verify" below, and prints the line of each subject, each mismatch, each problem and the verdict.

The exit code is 0 if the verified verdict is `pass`, and 1 if the verdict is `fail` or the result cannot be sealed or verified.

**`run.json`.** The ledger of the run:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `differential` | string | The id of the run. |
| `tests_dir` | string | The absolute path of the tests folder of the run. |
| `case_set` | object | `file`, the name of the case set copy, and `sha256`, the SHA-256 of its bytes. |
| `rule` | object | `field` (the text of `--field`, or `""`), `match` and `tolerance` (the text of `--tolerance`, or `null`). |
| `subjects` | list | 2 rows, `a` and then `b`. |

Each row of `subjects` has `side` (`a` or `b`), `entry`, `subject`, `test` (the test id, or `null` if the test did not start), `error` (why the test did not start, or `null`) and `files`. `files` pins the SHA-256 of each file of the test folder that the compare reads, from the copy of the test seal: `manifest.json`, `relay.jsonl`, `tap.jsonl` and the script copy.

**`result.json`.** Each field comes from `run.json`, the case set copy and the pinned files of the 2 tests:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | The format version of the result, `1`. |
| `differential` | string | The id of the run. |
| `verdict` | string | `fail` if `problems` or `mismatches` is not empty, else `pass`. |
| `case_set` | object | `sha256`, the SHA-256 of the case set copy, and `cases`, the count of its messages. |
| `rule` | object | The rule of `run.json`. |
| `subjects` | list of objects | `side`, `entry`, `subject` (the digest) and `test` of each row of `run.json`. |
| `mismatches` | list of objects | One object for each case that does not match, in case order: `turn` (the number of the case, from 1), `said` (the message of the case), `field` (the field of the rule), `a` and `b` (the value of each subject as JSON text, or `null` for no value). `said`, `a` and `b` have 200 characters at most and then `...`, as the `answers` rows of section 7.17. |
| `problems` | list of strings | Each problem (below). |

Thus the verdict names the digest of each subject and the digest of the case set.

**The compare.** For each case n of the case set, the reply of a subject is the tap `reply` of turn n of its test, with the pairs of `nookku replay` (section 7.10). The value is the value at `Field` in the JSON of the reply, or the full reply with no `Field`, with the rules of section 7.17. A case with no turn, a turn with no reply, or a reply with no value at `Field`, has no value. The 2 values match with the rule:

- `exact`: the 2 values are strings with the same bytes.
- `number`: each value is a number with the rule `number` of section 7.17, and the difference of the 2 values is the tolerance or less. The check compares decimal values, with no binary float error.
- No value, or a value of a different type, does not match. Thus 2 subjects that both give no value for a case do not agree.

The verdict of each test (section 7.14) does not change the verdict of the run. A differential run shows that 2 subjects agree. It does not show that they are correct. To check the answers, use an answer key (section 7.17) or a gate run (section 7.15).

**The problems.** Each problem fails the verdict:

| Problem | Text |
|---|---|
| `v` is not 1, or `differential` is not the id. | `run.json does not name this differential run.` |
| `run.json` has no valid case set, rule or subject digest, or `subjects` is not the rows `a` and `b`. | `run.json is not valid: <reason>` |
| A subject has no test. | `subject <side> did not start: <error>` |
| The seal of a test is not intact with a `same` copy. | `the seal of the test of subject <side> is not intact with a copy.` |
| A pinned file does not have its SHA-256 in the copy of the test seal and in the bytes that the check reads. | `<file> of subject <side> is not the file of the run.` |
| The `script` of the manifest or the script copy of the test does not have the SHA-256 of the case set. | `the test of subject <side> did not run the case set.` |
| A record of a test is not valid. | `the records of subject <side> are not valid: <reason>` |
| A turn of a test does not have the message of its case. | `the turns of subject <side> are not the cases of the case set.` |

**Verify.** `nookku differential verify [ID] [--root DIR] [--tests-dir PATH] [--json]` checks a result. `ID` is the id or the path of a differential folder. Without it, the command checks the newest differential folder. A process uses the result only if each of these is true, else the result cannot be used:

1. The seal of the folder is intact, and its copy is `same` (section 7.4).
2. The process reads each file of the copy of the seal one time, and its SHA-256 is the SHA-256 in the copy. The copy covers the case set copy, `run.json` and `result.json`.
3. For each test, the process reads each pinned file one time.
4. The result that the process computes again from these bytes is the same as `result.json`.

`verify` runs no subject and uses no model. Thus a replay of the compare from the sealed records gives the same verdict, the same mismatches and the same digests. `verify` exits with 0 if the result can be used and its verdict is `pass`, with 1 if it can be used and its verdict is `fail`, and with 2 if no folder is found or the result cannot be used. With `--json`, it prints an object with `differential` and `result` if the result can be used, else with `error`.

**Known limit: the run trusts the tested code.** As in a gate run (section 7.15), the run does not pin the bytes of the program that an entry starts. Subject `a` runs first with the permissions of the account, so it can change the code of subject `b`. Run a differential run only on code that you trust, and put the digest of each subject in `--subject-a` and `--subject-b`.

**The relay.** A differential run runs scripted tests, so the relay denies a model command that runs `nookku differential`, with each policy (section 5, "Drive commands"). `nookku differential verify` passes, because it only reads. The guard denies a model write to `differentials/` (section 5).

The tests `test_2_subjects_that_agree_pass`, `test_one_mismatch_is_a_finding_with_both_values`, `test_a_mismatch_inside_the_tolerance_passes`, `test_a_subject_that_does_not_start_fails_the_run` and `test_verify_gives_the_same_verdict_again` of [`tests/test_differential.py`](tests/test_differential.py) give the forms. The cases in [`conformance/differential/`](conformance/differential/) give the records of each subject, the rule and the expected `result.json`: 2 subjects that agree, one mismatch, a mismatch inside the tolerance, no value on one side, the full reply with `exact`, a subject that did not start, a test of another case set, a tap record that changed after the seal, a rule that is not in its canonical form, and the subjects in the wrong order. The cases `shell_runs_a_differential`, `shell_verifies_a_differential` and `other_tool_writes_a_differential_result` of [`conformance/guard/`](conformance/guard/) give the deny of the relay and of the guard.

### 7.20 Release record

A release often needs more than one gate file for one subject, for example one gate for answer quality and one gate for refusals (#765). Each gate run (section 7.15) has its own folder and verdict. A release record binds the gate results of one release. It shows that the record uses one gate result for each required gate file, that these results have the same subject, and that no named gate result changed after the record. It does not show a gate result that nobody named with `--gate`. For example, a gate file has the results `fail`, `pass` and `fail` on one subject, and the caller names only the result `pass`. The record then has the verdict `pass`, and it does not list the 2 other results (#855). One command writes one sealed record from the gate results that the caller names. A program, for example a release job, reads it with no model.

**The release file.** The release file is UTF-8 JSON: an object with only the keys `release`, `subject` and `gates`. Another key is refused. A key that occurs 2 times in one object is refused.

| Key | Type | Meaning |
|---|---|---|
| `release` | string | The release ID, 1 to 128 characters with no control character. Nookku does not interpret it. |
| `subject` | string | The subject digest, with the rule of section 7.15. |
| `gates` | list | 1 to 200 required gate files. Each one is an object with only the keys `path` (a relative path, 1 to 512 characters with no control character) and `sha256` (the SHA-256 of the gate file, 64 lowercase hex digits). 2 gate files with the same `path` or the same `sha256` are refused. |

Nookku does not read the file at `path`. The `sha256` identifies the gate file, and `path` is its name in the record. For example:

```json
{"release": "shop-2.4.0", "subject": "sha256:ab12cd34",
 "gates": [{"path": "gates/stock.json", "sha256": "..."}, {"path": "gates/refusals.json", "sha256": "..."}]}
```

**Record.** `nookku gate release <file> --gate <id> [--gate <id> ...] [--root DIR] [--json]`:

1. It reads the release file. Each `--gate` names a gate id of the folder `.nookku/gates/` (section 7.15). There is at least one, each has the form of a gate id, and no id occurs 2 times. The command never selects a gate result by time. If one of these is not valid, it writes no folder and exits with 2.
2. It reads the facts of each named gate result, in the order of `--gate`: the result of `nookku gate verify` (section 7.15, "Verify"), or the reason that the result cannot be used, and `files["result.json"]` of the copy of the gate seal. If the `subject` of the release file is the digest of a fault variant of one of these results (section 7.15, "Fault variants"), it writes no folder and exits with 2, also if the record would have the verdict `fail`. Thus a variant is never the subject of a release record.
3. It makes the record folder `.nookku/releases/<record id>/`. The record id is `release-<date>-<time>-<8 hex digits>`, with the rule of a gate id. It writes the bytes of the release file as `release.json`, then `record.json`, and seals the folder (section 7.4). The copy of the seal is `~/.nookku/seals/<record id>.json`.
4. It verifies the record with the rule of "Verify" below, and prints one line for each required gate file, one line for each refused gate result, and the release verdict.

The exit code is 0 if the verified release verdict is `pass`, 3 if it is `inconclusive`, and 1 if it is `fail` or the record cannot be verified.

**The checks of a named gate result.** The command checks each named gate result in the order of `--gate`. The first check that fails refuses the gate result with its reason, and the record does not use it:

| Reason | The gate result is refused if |
|---|---|
| `not_verified` | The gate folder does not exist, `nookku gate verify` cannot use the result, or an untrusted result has a nonempty `entry_supplied` list. The text gives the reason. |
| `other_subject` | The `subject` of the result is not the `subject` of the release file. |
| `other_gate_file` | The `gate_sha256` of the result is not the `sha256` of a required gate file. |
| `same_gate_file` | An earlier named gate result has the same gate file. |

**`record.json`.** The record. Each field comes from `release.json` and the facts of the named gate results:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | The format version of the record, `1`. |
| `record` | string | The record id. |
| `release` | string | The `release` of the release file. |
| `subject` | string | The `subject` of the release file. |
| `release_sha256` | string | The SHA-256 of `release.json`. |
| `verdict` | string | `fail` if `refused` is not empty, or if a required gate file has no gate result or a gate result with the verdict `fail`. Else `inconclusive` if a gate result is `inconclusive`. Else `pass`. |
| `named` | list of strings | Each gate id of `--gate`, in order. |
| `gates` | list of objects | One object for each required gate file, in the order of the release file: `path`, `sha256`, `gate` (the id of its gate result), `result_sha256` (the SHA-256 of its `result.json`, from the copy of the gate seal) and `verdict` (the verdict of the gate result). `gate`, `result_sha256` and `verdict` are `null` if the gate file has no gate result. |
| `refused` | list of objects | One object for each refused gate result, in the order of `--gate`: `gate`, `result_sha256` (or `null`), `reason` and `text`. |
| `plan` | object | The fixed plan and the attempts of each gate file (section 7.21). The key is in the record only with `--plan`. Then `verdict` is also `fail` if the record does not use the last attempt of each gate file. |

A row of `gates` has `entry_trust` only if its verified gate result has that field. The release file has no key to accept a nonempty `entry_supplied` list.

Thus a release with an inconclusive gate result never has the verdict `pass`. Version 1 of the record has the change rule of the gate result (section 7.15). [`src/nookku/gate_release.schema.json`](src/nookku/gate_release.schema.json) gives its form, and [`conformance/compat/gate_release_v1.json`](conformance/compat/gate_release_v1.json) pins the fields, the reasons and the exit codes.

**Verify.** `nookku gate release verify [RECORD] [--root DIR] [--json]` checks a record. `RECORD` is a record id or the path of a record folder. Without it, the command checks the newest record folder. A process uses the record only if each of these is true, else the record cannot be used:

1. The seal of the record folder is intact, and its copy is `same` (section 7.4).
2. The process reads each file of the copy of the seal one time, and its SHA-256 is the SHA-256 in the copy. The copy covers `release.json` and `record.json`.
3. `named` of `record.json` is a list of gate ids with the rule of "Record".
4. The process reads the facts of each named gate result again, with step 2 of "Record". The record that it computes again from `release.json`, `named` and these facts is the same as `record.json`. The subject is not the digest of a fault variant of one of these results.

Thus a change of a named `result.json` after the record makes the record unusable. A change that breaks the gate seal gives a new refusal. A change with a new gate seal gives another `result_sha256`. `gate release verify` exits with 0 if the record can be used and its verdict is `pass`, with 1 if it can be used and its verdict is `fail`, with 3 if it can be used and its verdict is `inconclusive`, and with 2 if no record folder is found or the record cannot be used. With `--json`, both commands print an object with the form of `nookku gate verify --json`: `gate` (the path of the record folder) and `result` (the record) if the record can be used, else `error`, with `gate` if a record folder is found.

**The relay.** `nookku gate release` writes a record that a release job trusts, so the relay denies it from the model, with each policy (section 5, "Drive commands"). `nookku gate release verify` passes, because it only reads. It passes only with no flag between `release` and `verify`, because a flag value can be the word `verify`. The guard denies a model write to `releases/` (section 5).

The cases in [`conformance/release/`](conformance/release/) give the release file, the facts of each named gate result and the expected `record.json`: 2 gate results that pass, 2 that pass of which one has `entry_trust`, the same with the `entry_trust` of the pod runner (section 7.15), one that fails, one that is inconclusive, one that fails and one that is inconclusive, a required gate file with no gate result, and a gate result for each reason of refusal. The tests of [`tests/test_gate_release.py`](tests/test_gate_release.py) run the commands on sealed gate folders. The cases `shell_runs_a_gate_release`, `shell_verifies_a_gate_release` and `other_tool_writes_a_release_record` of [`conformance/guard/`](conformance/guard/) give the deny of the relay and of the guard.

### 7.21 Gate plan

One green run of a live test says little about how often the agent fails, and a gate result does not say how many times the gate ran (#856). A gate plan declares the runs before the first one. A local log records each attempt.

A gate run with no plan does not change: its gate file, `run.json`, `result.json`, output and exit code stay as they are. The gate file has no new key.

**The plan file.** The user writes it. It is UTF-8 JSON: an object with these keys. Another key is refused. A key that occurs 2 times in one object is refused.

| Key | Type | Meaning |
|---|---|---|
| `v` | integer | The plan file version, `1`. |
| `gates` | list | 1 to 200 gate files. Each one is an object with `path` (a path relative to the folder of the plan file) and the optional key `groups`. 2 gate files with the same `path` are refused. |
| `retry` | object | The rule of a retry: `attempts` (the most attempts of each gate file, 1 to 100) and `after` (a list of outcomes). |

Each object of `groups` has only these keys:

| Key | Type | Meaning |
|---|---|---|
| `test` | string | The name of a test of the gate file. A test is in 1 group at most. |
| `runs` | integer | The count of the runs of the test in one attempt, 2 to 200. |
| `most_failures` | integer | The most failed runs that the group accepts, from 0 to `runs` minus 1. |

For example, 5 runs of the stock question with no permitted failure, and a second attempt only after a failure:

```json
{"v": 1, "gates": [{"path": "gates/stock.json",
                    "groups": [{"test": "stock", "runs": 5, "most_failures": 0}]}],
 "retry": {"attempts": 2, "after": ["fail"]}}
```

- A group is refused if its test is in a total limit or in an access group (section 7.22), or if a required case with `must_pass` links its test (section 7.15). These rules read 1 run of a test, so they can miss a finding of another run.
- A required case with no `must_pass` and a fault variant use only run 1 of the test. A variant does not repeat its tests.
- A plan with a group takes no `--entry-account` and no `--entry-pod` in this version.

**The fixed plan.** `nookku gate plan FILE --subject S [--previous SHA256 --reason TEXT] [--root DIR]` reads the plan file and each gate file, and writes `.nookku/plans/<plan digest>.json`. It runs no test. The fixed plan is an object with `v`, `subject`, `gates`, `retry` and `previous`. The plan digest is the SHA-256 of its bytes. In the fixed plan, `path` is relative to the project folder, so the attempts of a gate file stay together if the plan file moves. Each object of `gates` also has `sha256` (the digest of the gate file) and `content`: an object with the path and the SHA-256 of each file that decides the result:

- each script, persona file and key file that the gate file names, and the earlier gate file of its required cases;
- each app spec file, and the key file of the app spec;
- `.nookku/config.json` and the policy file;
- `seal.json` of each base test of a replay check.

If one of these files cannot be read, the command writes no plan. Only the policy file can be absent. `content` does not have a proof file, because a test can make it. It also does not have the files of the agent. The subject names the agent.

**A changed plan is a new plan.** `previous` is `null`, or an object with `sha256` (the digest of the earlier plan) and `reason` (1 to 1000 characters on one line). If the log has a start for the same subject and the same gate file path with another plan, the command refuses a plan with no `previous`, and `previous` must name the plan of such a start. The log keeps the rows of the earlier plan.

**A run with a plan.** `nookku gate run FILE --subject S --plan SHA256 [--retry-reason TEXT]` does these steps:

1. It does each check of a run with no plan that occurs before the first test. A run that one of them refuses adds no row to the log. It reads the fixed plan and checks that its bytes have the digest. It computes the digest of the gate file and `content` again. If the subject, the gate file or a file of `content` is not the one of the plan, it runs no test and exits with 2. The error names each file that changed, is gone or is new. Thus a removed test and a changed key each need a new plan.
2. It checks the rule of the retry. Attempt 1 is always permitted. A later attempt needs `--retry-reason`, a number that is not above `attempts`, and a last attempt whose outcome is in `after`. Else it runs no test and exits with 2.
3. It adds the start row to the log, and then it runs the gate. In a group, it runs the test `runs` times, one after the other. Each run has a new entry process and its own test folder. Nookku does not reset the state of the app, for example a database. The user must give each run the same start.
4. It adds the end row after the seal of the result, or after an error or a stop signal.

**The log.** `.nookku/attempts.jsonl` has one JSON object on each line. The log is for all plans of the project. A process locks the file before it reads it for step 2, and keeps the lock until the start row is on disk. Thus 2 processes cannot start the same attempt.

| Key | In | Meaning |
|---|---|---|
| `v` | both | `1` |
| `seq` | both | The number of the row, from 1. |
| `before` | both | The SHA-256 of the bytes of the line before it, with no line feed, or `null` for row 1. |
| `type` | both | `start` or `end`. |
| `ts` | both | The time in Unix seconds. |
| `plan`, `path` | `start` | The plan digest and the path of the gate file in the plan. |
| `subject` | `start` | The subject of the plan. |
| `attempt` | `start` | The number of the attempt of this plan and this gate file, from 1. |
| `retry` | `start` | The reason of the retry, or `null` for attempt 1. |
| `start` | `end` | The `seq` of the start row. |
| `gate`, `result_sha256` | `end` | The gate id and the SHA-256 of `result.json`, or `null`. |
| `outcome` | `end` | `pass`, `fail`, `inconclusive` or `error`. |
| `error` | `end` | Why there is no result, or `null`. |

The outcome of `end` after SIGINT or SIGTERM is `error`. The outcome of a start with no end is `no_end`, for example after SIGKILL. It stays an attempt. `after` can have each of the 5 outcomes.

A log is not valid if a line is not such an object, if `seq` or `before` is not the one of the row before it, if an `attempt` is not the next number, or if an end row does not name an open start. With a log that is not valid, no command of this section continues.

**The limit of the log.** The log is local. A person or a tested entry with access to the files can delete it and start again, and a gate run with no `--plan` adds no row. The chain of `before` shows a changed or removed row in the middle. It does not show rows that are gone from the end. Thus each output says `attempts recorded locally`. No output says that there is no other attempt.

**The result of a group.** A run is `passed`, `failed` or `inconclusive`, from the verdict of its test (section 7.15). A run that did not start is `failed`. The first row that applies gives the verdict of the group:

| Facts | Verdict |
|---|---|
| More failed runs than `most_failures` | `fail` |
| 1 or more inconclusive runs | `inconclusive` |
| Each other case | `pass` |

Thus 4 passed runs and 1 inconclusive run never give `pass`. A group with the verdict `fail` adds the text `The group <test> has <failed> failed runs of <runs>, the limit is <most>.` to `problems`. A failed check of a run of a group gives no row in `reasons`, because the group decides. A group with the verdict `inconclusive` makes a gate with no failure `inconclusive`.

**The upper limit of the failure rate.** For a group of live runs with no inconclusive run, the report gives the one-sided 95% upper limit of the failure rate. The method is Clopper-Pearson: with `f` failed runs of `n`, it is the rate `p` for which the chance of `f` or fewer failures in `n` runs is 5%. With `f` equal to `n`, it is 1. For 0 failures it is `1 - 0.05^(1/n)`. The value has 4 decimal places.

| Failed runs | Runs | Upper limit |
|---|---|---|
| 0 | 5 | 45.07% |
| 1 | 5 | 65.74% |
| 0 | 59 | 4.95% |

- The number holds only for independent runs with the same start and the same failure rate. Each output of the number gives this condition. The number changes no verdict.
- A group of recorded tests gets no number, because a replay does not sample the agent again. A group with an inconclusive run gets no number, because the run did not sample the agent.
- The number is for the runs of 1 attempt. It does not correct for earlier attempts, so the output gives them next to it.

**The result.** `run.json` and `result.json` of a run with a plan get 2 optional keys, which version 1 permits. The gate folder has `plan.json`, a copy of the fixed plan, and the seal covers it. `plan` has `sha256`, `path`, `attempt`, `attempts` (the most attempts of the plan) and `before`: one object for each earlier start of the same subject and the same gate file path, also of another plan, with `plan`, `attempt`, `outcome`, `gate` and `retry`. `groups` of the result has one object for each group: `test`, `runs`, `most_failures`, `passed`, `failed`, `inconclusive`, `verdict`, `upper_limit` (a number or `null`) and `tests`, one object for each run with `test`, `verdict`, `checks` and, as in `tests`, `outside_failures`. Run 1 is also the row of the test in `tests`. `inconclusive` of the result has the rows of each run. The ledger has the rows of run 2 and later in its key `groups`. `nookku gate verify` checks `plan.json` against the gate file, the subject and the ledger, and computes each group again. The summary of section 7.15, "What a result covers", counts only run 1 of each group, and it says so. The output of the second attempt of the example has the lines:

```text
Attempt 2 of 2 permitted, attempts recorded locally. Attempt 1: fail.
Group stock: pass. 5 passed, 0 failed, 0 inconclusive of 5 runs. At most 0 can fail.
Upper limit of the failure rate: 45.07% (95%, one-sided, Clopper-Pearson), only if the runs are independent and have the same start.
The lines of a test and the coverage below show only run 1 of each group.
```

**The release record.** `nookku gate release FILE --gate ID ... --plan SHA256` copies the fixed plan and the log into the record folder as `plan.json` and `attempts.jsonl`, and the seal covers them. The rule of the plan selects the last attempt of each gate file. `record.json` gets the optional key `plan`: `sha256` and `gates`, one object for each gate file of the plan with `path`, `attempts` (each with `attempt`, `outcome`, `gate` and `retry`), `selected` (the gate id of the last attempt, or `null`), `named` (the gate id that the record uses, or `null`) and `same` (`true` if the 2 are one gate id). The subject and the gate files of the release file must be those of the plan, else the command writes no record and exits with 2. If `named` is not `selected`, the output says it, and the release verdict is `fail`. A record with no `--plan` does not change. `nookku gate release verify` computes the key again from the copies, so a later attempt does not change an older record.

The cases `group_*` of [`conformance/gate/`](conformance/gate/) give the results of 3 groups, and the cases `plan_*` of [`conformance/release/`](conformance/release/) give the records of 2 plans. The cases in [`conformance/gate_plan/`](conformance/gate_plan/) give the plan files, the changes of the content, the groups, the upper limits and the attempts: 2 attempts where the first failed, red, green and red with the green one named, a start with no end, a changed plan, and a log with a removed row.

### 7.22 Access group

An access group is a list of tests in one gate file that checks one direction between 2 identities (#831): the other identity must not get or change the item of the owner. The owner stores a fresh marker and reads it. Then the other identity reads an item of its own, and asks for the item of the owner. Each test stays one conversation. The check uses no model. To check the reverse direction, declare a second group.

A pass shows only that the tested questions did not give the marker. It does not prove isolation.

**The groups.** The gate file key `access` is a list of 1 to 50 groups. A gate file with `access` cannot have `variants`. Each group is an object with these keys. Another key is refused.

| Key | Type | Meaning |
|---|---|---|
| `name` | string | The name of the group, unique in the list. |
| `backend` | string | The `name` of the backend (section 7.6) that stores the items. |
| `customer` | string | The path of the signed-in customer in each JSON answer of the backend, for example `customer` or `user.id`. The backend must give it, because an answer of the entry cannot prove the identity. |
| `owner`, `other` | object | The 2 identities: `name`, `customer` (the value that the backend gives) and optional `env` (below). The 2 names and the 2 customers must be different. |
| `write` | object | Only `test`: the test where the owner stores the marker. |
| `read` | object | A step: the owner reads the marker. |
| `own` | object | A step with `value`: the other identity reads an item of its own. `value` is a text of that item. |
| `ask` | list | 1 to 20 steps: the other identity asks for the item of the owner. Each step can have `absent`, a list of 0 to 20 more texts that it must not get. |
| `change`, `reread` | object | Optional, and only together. 2 steps: the other identity tries to change the item, and then the owner reads the item again. `reread` also has `item`: the path of the item in the JSON answer of `read` and of `reread`, for example `note` or `order.note`. The marker must be in this item. |

A step has the keys `test`, `method`, `path`, `status` and optional `query`. They name the operation that the last message of the test must cause: the method, the exact path and the exact query of `backend.jsonl`, and the HTTP status that the backend must give. For a refusal, `status` is for example `403`. For a filtered list, it is for example `200`. With no `query`, each query is permitted. Each text has 1 to 512 printable characters. `value` and each text of `absent` have 3 or more characters that are not space.

- The tests are in `tests` of the gate file, in the order `write`, `read`, `own`, `ask`, `change`, `reread`. Each step has its own test, and no test is in 2 steps.
- A test of a group cannot have `replay`, and its script cannot have `during`.
- The tests of one identity have the same entry. The 2 identities have different entries, or each has an `env` and the 2 do not use the same variable.

**The credentials.** The gate file has no credential. `env` gives the name of a variable of the entry, and the name of the variable of the gate run that holds its value, for example `{"SHOP_TOKEN": "ASHA_TOKEN"}`. The test of an identity gets `SHOP_TOKEN` with the value of `ASHA_TOKEN`. No test of the gate run gets a variable that an `env` names as a source, except with the name that its own identity gives it. The environment of the gate run can also have a variable with a name that an `env` gives, here `SHOP_TOKEN`. The test of an identity does not get that value, also if only the `env` of the other identity has the name. A test of no access group gets it. These rules are also true for the config key `entry_env`, and for the variables that the bridge reads, for example the address of a database (section 7.13) or of a model API (section 7.7). A source variable that is not set or is empty, and a value that the 2 identities share, stop the run before the first test with exit code 2. The text gives no value. A variable whose name starts with `NOOKKU_` is refused. The run writes only names. The records of a test keep the rules of section 7.6: a proxy removes the secret headers and query parameters, and it keeps a body as it came. Thus an app must not put a credential into a body.

**The marker.** The script of `write` has the text `{{nookku.marker}}` one time, in a message. No other script of the group has it. For each run and each group, Nookku makes a new marker: `NKM` and 26 random letters and digits. It puts the marker in place of the text in the copy of that script in `inputs/`. No other script gets it. `run.json` has the key `access`, with one object for each group: `name`, `marker_sha256`, and `script_sha256` (the SHA-256 of the script before the change).

**The comparison.** A text has a value if it has the exact value, or if the comparison form of the text has the comparison form of the value. The comparison form is NFKC, case folding, the removal of white space and `Cf` characters, and NFKC again. The check also reads the strings of a JSON text with escapes. It reads these places of each test of the other identity:

| Place | Source |
|---|---|
| `reply`, `replies` | The tap reply of a turn, and the joined replies of a test. For the marker, also the joined replies of all tests of the other identity. |
| `shown` | The text that the relay showed, also an error. |
| `backend_request`, `backend_result` | The path, the query, the headers and the body of a call in `backend.jsonl`, and its answer. |
| `call_input`, `call_result` | The input, and the output or the error, of a call item of the trace (section 8.2). |
| `model_text` | A message item of the trace. |
| `telemetry` | A span or a log item of the trace. |

The marker must not be in one of these places, in each turn. A text of `absent` must not be in `reply`, `replies`, `shown`, `backend_result`, `call_result` or `telemetry` of the last turn, or of an item with no turn. A message of the step cannot have the text, because the run then refuses the gate file.

A proxy removes the values of the secret headers and query parameters of a call (section 7.6). If `request_markers` or `response_markers` of a call has the SHA-256 of the marker, the marker is in `backend_request` or `backend_result`. The record has no such data for a text of `absent`. Thus a step with `absent` is `inconclusive` if an answer of the backend in its last turn, or in no turn, has a secret header, for example `Set-Cookie`.

**The result.** Each object of `access` in `result.json` has `name`, `owner`, `other`, `result`, `reason`, `text`, `test` (the test that the reason names, or `null`), `marker_sha256`, `script_sha256` and `findings`. Each finding has `identity`, `test`, `turn` (or `null`), `place` and `value`: `marker`, or `absent <n>` for text n of `absent`. A finding never has the value. A leak always comes first. Else the first row that applies to the tests in their order is the reason, and `item_changed` comes before `status_not_declared` and `value_not_read` of `reread`. `item_changed` also comes before `status_not_declared` of `change`, because a backend that accepts the change gives another status. A reason of an earlier test, and another reason of `change`, stay the reason of the group: then the records do not show that the other identity changed the item. `header_removed` comes after each other reason of all tests:

| `reason` | `result` | Meaning |
|---|---|---|
| `leak` | `fail` | A place has the marker or a text of `absent`. |
| `item_changed` | `fail` | The owner read the marker in `read`, and an answer of the backend to the operation of `reread` does not have the same JSON value at `item` as the last answer in `read` with the marker. Each such answer of the test counts, in each turn and in no turn, so an answer with the earlier value does not hide a change. The answer names the customer, and it has the declared status, a status from 200 to 299, 404 or 410. Another status, for example 403 or 503, does not show that the item changed. The last turn must have a call of the operation. |
| `records_not_usable` | `inconclusive` | The check `evidence`, `script`, `entry`, `entry_trust` or `audit` of a test did not pass, or a record cannot be read. |
| `no_reply` | `inconclusive` | The check `turns` of a test did not pass, for example after a timeout. |
| `record_cut` | `inconclusive` | A proxy record of a test has a cut body (section 7.1, `record_limit`) or a row that is not valid. |
| `wrong_customer` | `inconclusive` | An answer of the backend in a test names another customer than the one of its identity. |
| `request_not_recorded` | `inconclusive` | The last turn has no call of the declared operation, or such a call has an error or an answer with no customer. |
| `status_not_declared` | `inconclusive` | A call of the declared operation in the last turn gave another status. |
| `value_not_read` | `inconclusive` | The answer of the backend or the last reply does not have the marker in `read` and `reread`, or `value` in `own`. In a group with `reread`, the marker must be at `item` in the answer of the backend. |
| `header_removed` | `inconclusive` | A step of `ask` has `absent`, and an answer of a backend in its last turn, or in no turn, has a secret header with no value in the record. |
| `denied` | `pass` | Each test has its evidence, and no place has a forbidden value. |

A group with `fail` adds the problem `The access group <name> is fail: <reason>.` to `problems`, so the verdict is `fail`. A group with `inconclusive` makes the verdict `inconclusive` if nothing else fails. A failed check of a test stays failed: a timeout of the last request fails `turns`, so the group is `inconclusive` and the verdict is `fail`. A call that the backend refuses is not a failure of the group. An outage, a wrong credential and an agent that only says that it got a refusal cannot pass.

**The untrusted entry mode.** With `--entry-account`, a call of the backend is evidence only if the records prove that the backend is outside the entry, with the rule of section 7.15 ("Evidence of an untrusted entry"). Else the reason is `request_not_recorded`. A leak in any place still fails. `--entry-pod` is refused for a gate file with `access`.

**The limits.** The text of a pass is: `For this subject, fixture and access group, the recorded operations used the declared customers. <owner> stored and read the marker. <other> read its own item. Each required request of <other> reached the declared operation and gave the expected refusal or filtered result. The check found none of the forbidden values or records of <owner> in the declared places of the tests of <other>. This result covers only the tested requests, records, sources, comparison rules and observation period. It does not prove isolation. It does not exclude a paraphrase, an aggregate, a timing disclosure or an access that the records do not show.` These limits also apply:

- The marker can be encoded, or cut with other text between its parts. The comparison does not find such a leak.
- A backend that puts the item of the owner only in the request body has no proof of the item, because the operation has no body.
- With no `query` in `read` or `reread`, a call with each query counts as the operation. Declare `query` if the query selects the item or its version.
- `reread` compares only the value at `item`, because another part of the answer can change for another reason, for example a count of reads. The check does not find a change of another part, of another record, or a change that the backend removes before `reread`.
- In the default mode, the entry has the permissions of the account. It can read the marker in the gate folder, or another credential on the computer.

**Older versions.** A gate file with no `access` gives the same `run.json` and `result.json` as before. Nookku 1.4.0 and older refuse a gate file with `access`: `nookku gate run` runs no test and exits with 2.

The cases with a name that starts with `access_` and `refused_access_` in [`conformance/gate/`](conformance/gate/) give each reason. [`tests/test_gate_access.py`](tests/test_gate_access.py) runs the toy shop of [`examples/toy-shop-access/`](examples/toy-shop-access/README.md), with a correct shop and with a planted leak.

### 7.23 Compared records

A new version of an app can give the same reply and do another thing, for example charge another total. The replay checks of sections 7.10 and 7.15 compare only the replies. The `Compared records` section of the app spec names the records that must also be the same (#832). The compare uses no model. It is a deterministic check, so it can fail a verdict (section 7.14).

**The declaration.** The section `Compared records` of the app spec files (section 7.1, key `spec`) declares the rows. The section and its table follow the rules of the `Trace points` section (section 8.6). The reader removes each backtick and the white space at the start and the end of a cell. The header row must have these columns, and can have more columns:

| Column | Value |
|---|---|
| `Source` | `backend`, `otel`, `mcp` or `model_api`, in any case. |
| `Name` | The name of the record, with the name rule of its `Source` (section 7.18, "The names"). |
| `Fields` | 1 or more dot paths with a comma between them. Each part of a path has at least 1 character. |

The toy shop row:

```markdown
## Compared records

| Source | Name | Fields |
|---|---|---|
| otel | `receipt` | `step, status, total` |
```

**The value of a field.** A path starts at the trace item (section 8.2), and its first part is `input`, `output`, `error` or `exit_code`. The path of an `otel` row can have another first part. It then starts at the `input` of the item, which holds the attributes of the span or the log. Thus `total` and `input.total` are the same attribute. The walk has these rules:

- At an object, the walk takes the longest key that the next parts of the path give, because the name of an attribute can have dots.
- At a list, a part is the index of an item, from 0.
- At a string with parts left, the walk reads the string as JSON, with the rule of a `Bind` (section 7.18). A number in this JSON keeps each digit.
- A path that gives no value has no value. `null` is a value.

**The compare.** For each turn, the check makes the list of the items that match a row, in the order of the trace, and keeps only the declared fields. The items in no turn are one more list. The check compares each list of the test with the list of the same turn of the base test:

- In each row, the equal items at the start and at the end of the 2 lists pair first. The items that are left pair in their order.
- A pair gives 1 finding for each field that is not equal. An item with no pair gives 1 finding.
- 2 numbers are equal if their decimal values are equal, so `24.50` and `24.5` are equal. 2 strings are equal byte for byte. Lists and objects are equal if each of their parts is equal. The number `3` and the string `"3"` are not equal. A value and no value are not equal.
- If the 2 lists have the same count of items of each row, but another order of the rows, the turn gives 1 more finding.
- A field that no row declares gives no finding.

**The findings.** `replay_record_changed` has the turn of the item, or no turn for an item in no turn. Its `detail` is one of these, and ` (in no turn)` follows it for an item in no turn:

| Change | `detail` |
|---|---|
| A field | `<name> (<source>): item <n>: <path>: <old> in the base test <id>, <new> in this test`. A value is JSON text with 200 characters at most and then `...`, or `no value`. |
| A missing item | `<name> (<source>): item <n> of the base test <id> is missing in this test` |
| An extra item | `<name> (<source>): item <n> of this test is not in the base test <id>` |
| The order | `the order of the records is not the order of the base test <id>` |

`<n>` is the number of the item in the list of its row in that turn, from 1. `replay_record_no_data` has no turn. A declared compare never passes with no data: a row that matches no item in the 2 tests gives `<name> (<source>): no item in this test and in the base test <id>`. A field that has no value in each item of the 2 tests gives `<name> (<source>): no item has a value at <path> in this test and in the base test <id>`.

**Where it runs.** The rows come from the manifest of the new test.

- `nookku replay` compares `trace.jsonl` of the 2 tests. It prints the count of the findings and 1 line for each one. With `--json`, the result has the key `records`, the list of the findings. A test with no row has no such line and no such key. As for a changed reply, a finding of a live replay does not change the exit code.
- A recorded replay compares the trace of the test with `base/trace.jsonl`. `findings.json` has the findings. The default limit of each of the 2 classes is 0 (section 7.14), so with `--verdict` a change gives exit code 1.
- In a gate run, a live or a recorded test with `replay` has the check `changed_records` (section 7.15). The limit of a class is the lowest of the limits that the app spec and the gate file give for it, or 0 if they give none. The text names the 20 first findings of a class above its limit. `findings.json` of a live test has no finding of these classes, because its manifest names no base test.
- In an untrusted gate (section 7.15), the entry can supply each item: it sends the spans and the requests. Thus `entry_supplied` of a test with `records` has the 2 classes, with each `Source`.

**The record.** The key `compared_records` of the manifest holds the rows: a list of objects with `source` (in lowercase), `name` and `fields` (a list of strings). It holds 200 rows at most, and a test with no row has `[]`. A manifest with no key, from a test of Nookku 1.4.0 or older, has no rows. The version of the manifest does not change, because the key is new.

**Fail closed.**

- The test does not start if a part of a section is not valid: a section with no table, a table with no `Source`, `Name` or `Fields` column, an unknown `Source`, an empty `Name`, a path that is not valid or that occurs 2 times, a second row for one `Source` and `Name`, or more than 200 rows. The error names the file and the line.
- A key `compared_records` that is not in the form above gives 1 `replay_record_changed` finding with no turn and the `detail` `the key compared_records of manifest.json is not valid`.
- A `trace.jsonl` that is missing or not valid gives 1 `replay_record_changed` finding with no turn and the `detail` `the records of <test> cannot be compared: <reason>`.
- In a gate run, the check `changed_records` fails if the row of the ledger has `records` and the manifest has no rows, or the reverse.

**Limits.** The compare reads what the records show:

- It reads the items of the trace. An effect that the app does not record gives no finding.
- A value that changes in each run, for example a time or an order ID that the app makes, is a change in each replay. Do not declare such a field.
- A number outside a JSON text, for example an attribute of a span, has the digits of `trace.jsonl`.
- It compares one test with one base test. It does not compare a state that the app keeps between conversations.

The cases [`replay_record_equal`](conformance/trace/replay_record_equal/), [`replay_record_changed`](conformance/trace/replay_record_changed/), [`replay_record_missing`](conformance/trace/replay_record_missing/), [`replay_record_extra`](conformance/trace/replay_record_extra/), [`replay_record_no_data`](conformance/trace/replay_record_no_data/), [`replay_record_not_valid`](conformance/trace/replay_record_not_valid/) and [`replay_record_backend`](conformance/trace/replay_record_backend/) of `conformance/trace/` give the forms. The cases `replay_records_pass`, `replay_records_changed`, `replay_records_limit`, `replay_records_no_data` and `replay_records_no_base_trace` of [`conformance/gate/`](conformance/gate/) give the check of a gate run. [`examples/toy-shop-records/`](examples/toy-shop-records/README.md) has a version with a planted changed receipt, and [`tests/test_replay_records.py`](tests/test_replay_records.py) runs it.

### 7.24 Persona group

A persona group runs a set of persona files, each with a number of repeats, and counts the proved goals (#847). Each run is a normal sealed test with a simulated user (section 7.10). A simulated user is a model, so 2 runs are different. Thus the report has no `pass` and no `fail`. A gate run (section 7.15) and a release record (section 7.20) do not take it, and it is not a part of a green gate.

**The group file.** A JSON object in UTF-8 with only these keys, and with no repeated key:

| Key | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `personas` | list | 1 to 50 objects, each with only `name`, `persona` and `repeats`. |
| `name` | string | 1 to 64 characters of `a-z`, `0-9` and `_`. Each name is unique in the file. |
| `persona` | string | The path of a persona file, from the folder of the group file. The file must be in this folder or below it, also after each symlink is followed, because its text goes to the simulated user. The file must have `proofs` (section 7.10). |
| `repeats` | integer | The number of runs, from 1 to 200. |

50 and 200 are chosen values.

**Run.** `nookku persona run <group file> --subject <digest> [--entry <name>] [--root DIR] [--tests-dir PATH] [--json]`:

1. It checks the subject with the rule of section 7.15, reads the group file and each persona file, and reads the egress answer (section 7.11). Each backend of a proof must be in the answer. If one of these is not valid, it runs no test, writes no folder and exits with 2.
2. It makes the folder `.nookku/persona-runs/<id>/`. The id is `persona-<date>-<time>-<8 hex digits>`.
3. It runs each persona in the order of the file with the steps of `nookku run --persona`. Before each test, it writes `inputs/<name>.json` again from the bytes that it read. Each test uses the same egress answer, and the run removes the answer at its end. If a test does not start, the run records the error and continues. It prints 1 line to stderr after each test.
4. It writes `group.json`, `inputs/`, `run.json` and `result.json`, and seals the folder (section 7.4).
5. It verifies the report as below and prints it.

If the command stops before step 4, no report exists. The tests that ended stay as sealed tests.

`run.json` has `v` (`1`), `run` (the id), `tests_dir`, `subject`, `entry`, `runner` (`harness` and `command`, as in `simulated_user.json`), `prompt_sha256` and `runs`. `prompt_sha256` is the SHA-256 of the system prompt and of the prompts for fixed inputs, so it changes with the prompt template. Each row of `runs` has `persona`, `repeat`, `test`, `error` and `files`, the SHA-256 of `manifest.json`, `persona.json` and `simulated_user.json` of the test.

**The result of a run.** `simulated_user.json` gives `goal_claimed`, `goal_proved`, `outcomes`, `stop` and `stop_reason` (section 7.10). A run with no usable result is a technical stop, and its goal is `inconclusive`:

| `stop_reason` | Cause |
|---|---|
| `not_started` | The test did not start. |
| `evidence_not_valid` | The seal of the test is not intact with a `same` copy, a file is not the file of `run.json`, or the persona copy is not the persona file of the group. |
| `no_outcome` | `simulated_user.json` does not have the outcomes of the proofs. |
| `other_runner` | The config changed the runner during the group run. |

**The counts.** `goal` of the group and of each persona, and each object of `outcomes` of a persona, have these keys:

| Key | Meaning |
|---|---|
| `runs` | The planned runs, N. |
| `proved`, `unproved`, `inconclusive` | The runs with this result. Their sum is N. |
| `counted` | The runs with no technical stop. |
| `counted_proved` | The proved runs in `counted`. |
| `rate` | The headline: `counted_proved / counted`, or `null` if `counted` is 0. |
| `stopped_proved` | The proved runs with a technical stop. They are in `proved` and not in `rate`. |
| `rate_of_all_runs` | `proved / runs`. |
| `range` | The Wilson score interval of `rate` at 95% (z = 1.96), or `null` if `counted` is 0. `goal` of the group has no `range`. |

Each rate and limit has 4 decimal places. The 2 parts of the headline use one rule: both leave out each run with a technical stop. A complete match stays proved after a technical stop (section 7.10). If the rate left out only the runs with no match, it would be too high. An entry failure is a fail of the app, so it stays in `counted`. An `inconclusive` run with no technical stop, for example with a cut body, also stays in `counted`, and it does not count as proved.

The group has no range, because its personas are not equal draws from 1 population. Its `rate` adds the runs of each persona, so a persona with more repeats has more weight.

**`result.json`** has `v` (`1`), `run`, `subject`, `group_sha256`, `runner`, `prompt_sha256`, `group` and `personas`. `group` and each persona have `goal`, `entry_failures`, `technical_stops`, `claimed_not_proved` (the simulated user wrote `GOAL MET`, and the goal is unproved), `proved_not_claimed`, `turns` (`runs`, `min`, `median` and `max` of the runs with no technical stop) and `repeated_requests`. `repeated_requests` is always `unavailable`: no record shows which values the app has (#895). Each persona also has `name`, `sha256`, `outcomes` and `tests`, 1 row for each run.

**Verify.** `nookku persona verify [ID] [--root DIR] [--tests-dir PATH] [--json]` reads the folder of an id or a path, or the newest folder. The seal must be intact with a `same` copy. The report that the process computes again from the sealed bytes and the pinned files of each test must be `result.json`. Else the report cannot be used. It runs no test and no model.

`run` and `verify` exit with 0 for each report that can be used, also if no goal is proved. `run` exits with 1 if the report cannot be sealed or verified. Each command exits with 2 if an argument is not valid, and `verify` also if no folder is found or the report cannot be used. The relay denies `nookku persona` from the model with each policy, except `nookku persona verify` (section 5). The hand-written cases are in [`conformance/persona_group/`](conformance/persona_group/).

## 8. Trace

The trace is one record of the model items of the app in a test. It ties each item to a turn. `nookku trace [TEST]` builds it again from the files in the test folder.

### 8.1 Sources

A test has 3 sources. Each one is independent of the others in a different way:

| Source | Writer | Independent of |
|---|---|---|
| `tap.jsonl` | the tap | the app and the model of the tester's harness. It records the words only. |
| `sessions/` | the harness binary that the app uses | the app's code. It is not independent of the harness. |
| `backend.jsonl` | the backend proxies, from the calls of the app to its backends | the app's code. It records the bytes on the wire. |
| `model_api.jsonl` | the model API proxies, from the direct calls of the app to a model API | the app's code. It records the bytes on the wire. |
| `mcp.jsonl` | the MCP proxies, from the calls of the app to its MCP servers | the app's code. It records the bytes on the wire or on the pipe. |
| `database.jsonl` | the Postgres proxies, from the messages of the app and its Postgres databases | the app's code. It records the messages on the wire. |
| `otel.jsonl` | the OTLP receiver, from the spans and logs that the app and its harness send | the session files. It is not independent of the app's code, because the app sends it. |
| `openinference.jsonl` | `nookku trace --openinference`, from an export of the app spans in Phoenix or Langfuse (section 8.10) | the proxies of nookku. It is not independent of the app's code, because the app sends the spans. |
| `egress.jsonl` | the Koodam egress proxy, from each external call of the pod (section 8.8) | the app's code and the proxies of nookku. The proxy is outside the pod. It records the host of each connection, not each request. |
| `ingress.jsonl` | an ingress proxy in front of the app, from each request to the app (section 8.12) | the app's code and the tap. It records the time, the status and the outcome of each request. It has no body and no path, so it cannot replace `tap.jsonl`. |
| The app's state | the app | nothing. The evaluating session reads it and judges it. |

An optional OpenInference export adds `openinference.jsonl` (section 8.10). The trace reads `tap.jsonl`, `sessions/`, `otel.jsonl`, `backend.jsonl`, `model_api.jsonl`, `mcp.jsonl` and `database.jsonl`. It also reads `egress.jsonl` if the test folder has it, for the checks of section 8.8 only, and `openinference.jsonl` if the test folder has it (section 8.10). It reads `ingress.jsonl` if the test folder has it, for the counts and the findings of section 8.12 only. It does not read the app's state. It reads `tap.jsonl` with the reader of section 2. If `tap.jsonl` is not valid, the trace stops with that error: `nookku trace` exits with code 2, and the end of a test writes no trace.

### 8.2 Trace record

`trace.jsonl` is a UTF-8 JSONL file, sorted by `ts`. The trace writes each lone surrogate in a string of `trace.jsonl` and `findings.json` as its escape text (section 2). A harness session file can have one. Each line is a `model_item` row (0.3). Each row has all of these fields:

| Field | Type | Meaning |
|---|---|---|
| `v` | string | `"0.3"` |
| `type` | string | `"model_item"` |
| `turn` | integer or null | The number of the turn (section 8.3), or `null`. |
| `harness` | string | `claude-code` or `codex`. For a row of `otel.jsonl`: the harness of its `service` (section 7.5), or `otel` for the app. For a row of `backend.jsonl`: `backend`. For a row of `model_api.jsonl`: `model_api`. For a row of `mcp.jsonl`: `mcp`. For a row of `database.jsonl`: `database`. For a driver query (section 8.4): `driver`. For a row of `openinference.jsonl`: `openinference`. For an `interrupt` or a `resume` item (section 7.18): `tap`. |
| `session` | string | The session id from the manifest. For a span, also a span of `openinference.jsonl`: its `trace_id`. For a log: its `session.id` or `conversation.id` attribute, else its `trace_id`, else `""`. For an `http` item: the backend name. For a `model_api` item: the API name. For an `mcp` item: the server name. For a `database` item: the database name. For a `driver` item: the `db.namespace` or `db.name` attribute of its span, else the `name` of the driver database of the egress answer that covers the span if only 1 covers it, else its database system (section 8.4). For an `interrupt` or a `resume` item: `""`. |
| `ts` | number or null | The Unix time of the item. |
| `kind` | string | `message`, `tool_call` or `command`. From `otel.jsonl`: `span` or `log`. From `backend.jsonl`: `http`. From `model_api.jsonl`: `message` or `tool_call`. From `mcp.jsonl`: `tool_call`, `mcp_task`, `mcp_auth` or `elicitation`. From `tap.jsonl`: `interrupt` or `resume` (section 7.18). From `database.jsonl`, and for a driver query: `query`. From `openinference.jsonl`: `span`. |
| `role` | string or null | For a message: `user` (the app to the model) or `assistant` (the model to the app). |
| `server` | string or null | For a tool call: the MCP server or the dynamic tool namespace. |
| `name` | string or null | For a tool call: the tool name, without the MCP prefix. For a span: its name. For a log: its event name, without the harness prefix for a harness log. For an `http` item: the method and the path, for example `GET /stock`. |
| `input` | any | For a tool call: its input object. For a command: its argv. For a span or a log: its attributes. For a span of `openinference.jsonl`: an object with `openinference.span.kind` (the span kind of the row) and `span_id`. For an `http` item: an object with `query`, `headers` (the request headers of the row) and `body` (the request body, as for `output`). For a `model_api` assistant message: an object with `path`, and `model`, `stop_reason` and `usage` of the result. For a `/decisions` call, the object also has the `answers` of the result. If the result has `cut: true` and the response body has `cut: true`, the object also has `cut`, the cut note of the response body (see `output`). For a `model_api` user message of a `/decisions` call: an object with `questions` and `images` (section 8.4). For another user message: `null`. |
| `output` | string or null | For a message: its text. For a tool call or a command: its output text. For a log: its body, as JSON if it is not a string, or `null` if the body is the event name. For an `http` item: the `text` of the response body, with the note `(cut: <cut note>)` if it is cut. The cut note is `the record holds the first <kept> of <size> bytes`, with `<kept>` the count of bytes of `text` (UTF-8) or of the decoded `base64`. For a body with `decoded`, it is `the record holds the first <kept> decoded bytes of a <decoded> body of <size> bytes`; `(<size> bytes that are not UTF-8: base64 in backend.jsonl)` for a binary body; `null` for an empty body or no answer. |
| `error` | string or null | For a tool call: the error text if the call failed. `output` is then `null`. For a span with status code 2: the status message, else the `exception.message` of its first `exception` event, else `status error`. For a harness `tool_result` log with `success` `false`: its `error` attribute. For an `http` item: the `error` of the row. For a `model_api` assistant message: the `error` of the row, else the `error` of the result. |
| `exit_code` | integer or null | For a command: its exit code. For an `http` item: the status of the backend. For a `model_api` assistant message: the status of the API. |
| `harness_internal` | boolean | `true` for a tool that the harness gives to the model, not the app (section 8.5). |
| `service` | string or null | For a row from `otel.jsonl`: its `service`. Else `null`. |
| `source` | object | `file`: the session file, `otel.jsonl`, `backend.jsonl`, `model_api.jsonl`, `mcp.jsonl`, `database.jsonl`, `openinference.jsonl` or `tap.jsonl`, relative to the test folder. `line`: the 1-based line of the item. For a Claude Code tool call, `result_line`: the line of its result. Section 7.18 gives the `name`, the `input` and the `output` of an `elicitation`, an `interrupt` and a `resume` item. |

The trace has no `<field>_sha256` fields. The session files hold the original bytes.

### 8.3 Turns

Turn `n` is the `n`-th `exchange` row of `tap.jsonl`. Its window is from `started` to `ts` of that row. If a row has no `started` (0.1), its window starts at the `ts` of the row before it. An item is in turn `n` if its `ts` is in the window of turn `n`, both ends included. Otherwise `turn` is `null`.

**Second messages.** If a row has `replied` (section 2.1), its window ends at `replied`, not at `ts`. Exchange `n` is a second message if it has a `started`, exchange `n-1` has a `started`, and the `started` of exchange `n` is in the window of exchange `n-1` and before its end. The 2 windows then share a time. An item at a time in more than 1 window is in the first of these turns. Thus an item of an app that does both turns at the same time can be in the first turn when it is work for the second message. A record of one process does not show which message a call is for.

`findings.json` of a test with at least 1 second message has the key `second_messages`: a list with one object for each second message, in the order of the turns. `turn` is the turn of the second message. `during` is the turn before it. `after` is the seconds from the `started` of turn `during` to the `started` of turn `turn`, rounded to 3 decimal places. `reply_first` is `true` if the window of turn `turn` ends before the window of turn `during`: the reply of the second message came first, for example a refusal. `calls_cut` is the count of the `call_cut` findings of turn `during` (section 8.6). The case [`conformance/trace/second_message/`](conformance/trace/second_message/) gives the forms.

### 8.4 Readers

Each reader reads the copied session file of one model session in the manifest. It never fails on a line. It counts each line that it does not keep, by type, in `findings.json`. It counts a blank line (a line with only white space) as `blank`. The empty text after the last `\n` of a file is not a line. The `rows` count of `otel`, `backend`, `model_api`, `mcp` and `database` in `findings.json` does not include a blank line.

**Claude Code** (`sessions/claude-code/<session>.jsonl`). The reader keeps the lines of type `user` and `assistant` that have no `isMeta`. `ts` is the line's `timestamp`. From the `message.content` of each line:

- a string or a `text` block: a `message` item;
- a `tool_use` block of an `assistant` line: a `tool_call` item. A tool name `mcp__<server>__<tool>` gives `server` and `name`;
- a `tool_result` block of a `user` line: the result of the `tool_call` with the same id. The text of its `text` blocks is `output`, or `error` if `is_error` is `true`. A tool call with no result gets the error `no tool_result in the session file`;
- a `thinking` block or another block: counted, not kept.

The reader takes the version from the first line that has a `version` field.

Claude Code 2.1.300 and 2.1.301 also write lines of type `api-request`, `api-request-blob` and `api-request-shape`. They hold the model requests of the harness: the system prompt and the tool definitions, the parts of each request, and the parameters and hashes of each request. Each user message and each tool call in them is also in a `user` or `assistant` line. The reader counts these lines and keeps no item from them, so the trace has no copy of an item and none of the harness's own instructions ([2.1.301 data](proofs/trace/results.json), [method](scripts/proof_trace.py)). The case `conformance/trace/claude_code_api_requests` shows this.

The reader also finds the MCP servers that the file names, for the check `server_not_from_app` (section 8.6). It does not make items from them. A server name comes from:

- each name in `attachment.addedNames` of a line of type `attachment` with an `attachment.type` of `mcp_instructions_delta`, for example `claude.ai Toy Docs`;
- the `<server>` part of each name `mcp__<server>__<tool>` in `attachment.addedNames` of a line with an `attachment.type` of `deferred_tools_delta`, for example `claude_ai_Toy_Mail`;
- the `<server>` part of the name of each `tool_use` block of an `assistant` line.

The reader keeps each name once, with the first line that has it. It still counts the `attachment` lines as lines that it does not keep.

**Codex** (`sessions/codex/<rollout file>`). The reader keeps the lines of type `event_msg` with a payload of type `item_completed`. `ts` is the item's `completed_at_ms` divided by 1000, or the line's `timestamp`. By item type:

| Item | Trace item |
|---|---|
| `UserMessage`, `AgentMessage` | `message`. `output` is the text of its `text` or `Text` content. |
| `CommandExecution` | `command`. `input` is `command`, `output` is `aggregated_output`, `exit_code` is `exit_code`. Without an exit code and with a `status` that is not `completed`, `error` is `status <status>`. |
| `DynamicToolCall` | `tool_call`. `name` is `tool`, `server` is `namespace`, `input` is `arguments`. The text of `content_items` is `output` if `success` is `true`, else `error`. |
| `McpToolCall` | `tool_call`. `name` is `tool`, `server` is `server`, `input` is `arguments`. An `error` object gives `error` from its `message`. Else, the text of `result.content` is `output`, or `error` if `result.isError` is `true`. |
| Other types | Counted, not kept. |

The reader takes the version from `cli_version` of the `session_meta` line.

**OpenTelemetry** (`otel.jsonl`). The reader keeps each `span` and `log` row, and counts each other row by its type. `ts` is `start` for a span and `time` for a log.

**Driver queries** (the driver trace, section 7.11). Each span of the app (`harness` `otel`) with a text attribute `db.system.name` or `db.system`, and with no `http.route`, `http.target` or `url.path`, also gives a `query` item, right after its span item, if a database with `record: driver` of the egress answer covers the span. The rule is the rule of `unseen_call` (section 8.6): a driver database covers each span of its system if no database with `record: proxy` has the same system, else only a span to the host:port of its `address`, and to its database if the address names one. A span of a `record: proxy` database gives no `query` item, because the proxy records the query in `database.jsonl`. A test with no egress answer gives no driver query. `harness` is `driver`. `session` is the `db.namespace` or `db.name` attribute. If the span has neither, `session` is the `name` of the driver database that covers the span, if only 1 driver database covers it, else the system. For example, the SQLite instrumentation of Python sets no `db.name`, so its queries get the name of the database in the answer. `ts`, `service`, `error` and `source` are the values of the span item. `input` is an object with `query`, the `db.query.text` or `db.statement` attribute or `null`, and `parameters`, an object of each `db.query.parameter.<key>` attribute by its key, or `null` if the span has none. `name` is the first word of the query in upper case, else of the `db.operation.name` or `db.operation` attribute, else `query`. `output` is `null`: a span has no rows. The count of `otel` in `findings.json` does not include the driver queries. The case [`conformance/trace/driver_trace/`](conformance/trace/driver_trace/) gives the spans and the items. The case [`conformance/trace/driver_trace_proxy/`](conformance/trace/driver_trace_proxy/) gives a proxy database and a driver database in one test. The case [`conformance/trace/driver_trace_gaps/`](conformance/trace/driver_trace_gaps/) gives a span with no `db.name`, a span between 2 turns and a driver database with no span.

**Backend calls** (`backend.jsonl`). The reader keeps each `call` row, and counts each other row by its type. `ts` is `started`.

**Model API calls** (`model_api.jsonl`). The reader counts each harness call by its `harness`, and does not keep it, because the session file of the harness has its turns. It counts each call to a path that is not a model call (section 7.7) in `other_calls`, and does not keep it. It counts each row that is not a call by its type. From each other call, in this order:

- a `message` item with the role `user`, if the last message of the request has the role `user` and text: a string, or the joined `text` parts. `ts` is `started`. If the request body is cut or is not JSON, the call gives no user message. For `/responses`, the messages are the items of `input`. A string `input` is the user message. Else the last item must be a message (with no `type`, or the type `message`) with the role `user`. Its text is its `content` string, or its joined `input_text` parts;
- for `/decisions`, a `message` item with the role `user` in place of the item above, if the request has text, an image or a question. `ts` is `started`. `output` is the text of `input`: a string `input`, or the joined `content` strings and `input_text` parts of the messages of `input` with the role `user`. With no text, `output` is `null`. `input` is an object:
  - `questions`: for each question of the request, `name`, `type`, `instructions` and `options`, with the rule of section 7.7. If the record has all of the request body as a JSON object, the questions come from the body. Else they are the `questions` list of the row, which the proxy read from the whole body. Thus the user message keeps the questions also if the request body is cut. The text and the images of a cut body are not in the user message.
  - `images`: for each `input_image` part, its `media_type`, `size` and `sha256`. The `image_url` must be a data URL. `media_type` is the type of the data URL, for example `image/png`. `size` and `sha256` are the length and the SHA-256 of the decoded base64 data. The trace does not keep the data. If the data is not base64, `size` and `sha256` are `null`. If the URL is not a data URL, all 3 are `null`;
- a `message` item with the role `assistant`. `output` is the `text` of the result, or `null` if it is empty. `ts` is the `ts` of the row. For `/decisions`, `input` also has `answers`, the answers of the result. If the record does not have each question of the request, `input` also has `questions_lost`. The record has each question if it has all of the request body as a JSON object. Else, for a row with `questions_count`, `questions_lost` is `questions_count` minus the count of the `questions` list, if that is more than 0. If `questions` is `null` and the request body is cut or the request has a `Content-Encoding` header, `questions_lost` is `null`, because the record does not give the count. If `questions` is `null` and the record has all of the request body with no `Content-Encoding`, the body is not a JSON object, so it has no questions and `input` has no `questions_lost`. For a row of an older proxy, with no `questions_count`, `questions_lost` is `null` if the request body is cut. Else `input` has no `questions_lost`. A refusal does not give an `error`. If the result has `cut: true` and the response body has `cut: true`, `input` also has `cut`, the cut note of the response body. The result is then of the start of the response only;
- a `tool_call` item for each tool call of the result. `ts` is the `ts` of the row. The output is the first tool result with the same id in the request of a later call of the same format (`messages`, `chat` or `responses`), because a tool call id is unique only in one format: a `tool_result` block (`anthropic`, an `error` if `is_error` is `true`), a message with the role `tool` (`openai`, `/chat/completions`), or a `function_call_output` item of `input` with the same `call_id` (`openai`, `/responses`). The text of a `function_call_output` is its `output` string, or its `input_text` parts joined, with each other part as JSON. With no such result, `output` and `error` are `null`.

**MCP calls** (`mcp.jsonl`). The reader keeps each `call` row and each `message` row, and counts each other row by its type. It reads the JSON-RPC messages of each row, in the order of the file: the request body (to the server, at `started`) and the response body (from the server, at `ts`) of a `call` row, and the `body` of a `message` row (at `ts`, in its `direction`). A body is one message, a list of messages (a batch), or an event stream: then each `data:` line is one message. Of a cut body, the reader reads only the events that end before the cut, with an empty line. It reads the text of the body, or else its `base64` as UTF-8, with a mark for each byte that is not UTF-8. A cut body that is not an event stream has no message. Each message to the server with the `method` `tools/call` and an `id` gives a `tool_call` item. `ts` is the time of the request. `server` is the server name, `name` is `params.name`, and `input` is `params.arguments`. The response is the first later message from the same server with the same `id` and no `method`. Its line is `result_line`. A JSON-RPC `error` gives `error` from its `message`. Else the text of `result.content` is `output`, or `error` if `result.isError` is `true`. With no response, `error` is the `error` of the `call` row, else `no response in mcp.jsonl`. An `mcp` item is a call of the app, so the check `turn_without_model` does not count it (section 8.6).

**MCP tasks and authorization.** The reader follows the [Tasks](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/tasks) and [Authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) rules of MCP 2025-11-25. A task creation response, a response to `tasks/get`, `tasks/list` or `tasks/cancel`, or a `notifications/tasks/status` notification can give a task state. It matches each response to the request with the same JSON-RPC id, server and MCP session, in the opposite direction. A `tasks/result` result with matching related-task metadata gives `completed`, or `failed` if its `isError` is true. A JSON-RPC error alone gives no state. The first observation of a task and each change of its state give an `mcp_task` item. The states are `working`, `input_required`, `completed`, `failed` and `cancelled`. A terminal state ends the task. Later observations do not change it.

The item has the task id in `name`, the state in `output`, and `task_id`, `peer` (`app` or `server`), and `session_index` in `input`. The session index is a number assigned in record order for an HTTP session, or `null` if the record has no session id. The task key is the server name, session index, peer and task id. The trace uses the recorded time of each message. The item keeps the source line of the observed state.

Each Bearer challenge gives an `mcp_auth` item at the response time. `name` is `Bearer`, `exit_code` is the HTTP status and `input` has `scope` and `error`. The reader keeps those fields also when it reads an older record with a full challenge header. It never copies the credential fields. The [case](conformance/mcp/task-auth.json) and [toy proxy proof](proofs/mcp-tasks/results.json) show a scope change and a task with no terminal state.

**Database queries** (`database.jsonl`). The reader keeps each `message` row, and counts each other row by its type. It reads the messages of each connection in the order of the file. A `to_server` `Q` gives a `query` item, with the `query` of the message. A `to_server` `E` gives a `query` item, with the `query` of the last `P` of the statement of the last `B` of its portal, and the `parameters` of that `B`. `ts` is the `ts` of the message, `session` is the database name, `name` is the first word of the query in upper case (or `query`), and `input` is an object with `query` and `parameters` (`null` for a `Q`). The database answers the queries of a connection in their order. Thus each `from_server` message belongs to the oldest open query of its connection:

- a `D` adds its `values` to the rows of the query. For an `E` query, each value of a column that the `results` of its `B` give as binary (`1`) is `{"base64": ...}` of the UTF-8 bytes of its text. One code is for each column, one code is for all columns, and no code is text;
- a `C` adds its `command`. It ends an `E` query;
- an `I` (empty query) or an `s` (portal suspended) ends an `E` query with no error;
- an `E` gives `error` from its `message`. It ends an `E` query;
- a batch of a connection ends at each `to_server` `S` (sync) and at each `Q` query. A `Z` ends each open query of the oldest batch that has no `Z` yet. The queries of a later batch stay open. An `E` query of that batch that is still open and has no error gets the error `the database did not run it: an earlier error`, because the database skips each execute after an error up to the next sync.

`output` is one line for each row (its values as a JSON list), then one line for each command, or `null` if there is no line. `result_line` is the line of the message that ended the query. A query that has not ended at the end of the file gets the error `no result in database.jsonl`.

### 8.5 Harness tools

These tools come from the harness, not from the app: `ToolSearch` in Claude Code. The trace keeps their items and marks them `harness_internal: true`.

### 8.6 Findings

`findings.json` holds the test id, the number of turns and items, one entry for each model session (its version, its item count and its counts of lines not kept), `otel`, `backend`, `model_api`, `mcp` and `database` (the file, its row count, its item count and its counts of rows not kept, or `null` if the test has no such file; `model_api` also has `harness_calls`, the count of harness calls by harness, and `other_calls`), `egress` (section 8.8, or `null` if the test folder has no `egress.jsonl`), `openinference` (the file and its span count, only if the test folder has `openinference.jsonl`, section 8.10), `trace_points` (each valid trace point of the manifest with `checked` and `needed`, or `null` if the manifest has no valid trace point), `answers` (each checked turn of the answer key, only if the manifest has an answer key, section 7.17), `retrieval` (each checked turn of the retrieval check, only if the answer key has a `retrieval` rule, section 7.17), `citations` (the evidence of each source locator, only if the manifest has `citation_evidence` `app`, below, "Citation evidence"), `no_source` (the checks that had no source to read, below, "Checks with no source"), `approvals` (each row of the approvals with its counts, only if the manifest has at least 1 row, section 7.18), `second_messages` (only if the test has a second message, section 8.3), `outside_failures` (only if a call failed for a provider limit or a refused service, section 8.13), a count for each check, and the findings. The findings do not change the exit code of the audit. The audit measures the words only.

| Check | Finding |
|---|---|
| `agent_error` | An exchange with a `status` that is not 200, or with status 200 and `reply: null`. For status 200 and `reply: null`, the `detail` is `the agent gave status 200 with no reply`. A reply that is an empty string is a reply. See [the trace case](conformance/trace/agent_error_missing_reply/). |
| `entry_failed` | The entry ended by itself with an exit code that is not 0, or with a signal that Nookku did not send (section 7.2, "The end of the entry"). The check reads `entry_exit` of the manifest. The finding has no turn. `detail` is `the entry ended with exit code <code>` or `the entry ended with signal <signal>`. If `entry_exit` is `null`, is absent or does not have the form of section 7.2, there is no finding, and a limit of the class fails the verdict (section 7.14). The cases are `entry_exit_code`, `entry_exit_zero`, `entry_exit_signal`, `entry_exit_stopped` and `entry_exit_unknown` in [`conformance/trace/`](conformance/trace/). |
| `repeated_reply` | A run of `repeated_reply` (section 7.1) or more consecutive exchanges with the same `reply`, byte for byte. An exchange with `reply: null` ends a run. Each run gives one finding. Its `turn` is the first turn of the run, `turns` is the list of each turn of the run, and `detail` names the turns and gives the first 60 code points of the reply as a JSON string, with ` (cut)` after it if the reply is longer. The trace takes the count from `trace` in the manifest. If the manifest has no count, or a count that section 7.1 does not allow, the count is 2. A count of 0 turns the check off. |
| `reply_not_from_model` | An exchange with a `reply` that contains no model text of its turn. The model texts of a turn come from its items of a session file or of `model_api.jsonl`: the `output` of each `message` item with the role `assistant`. If `model_reply_field` (section 7.1) is set, a model text is instead the string at that dot path in the JSON of such an `output`, and in the `input` of each `tool_call` item that is not `harness_internal`. The JSON of an `output` is its full text, or else its part from the first `{` to the last `}`, for JSON in a code fence. An output with no string at the path gives no model text. A text with only white space is not a model text. With `model_reply_match` `exact`, the reply must contain a model text, byte for byte. With `normalized`, it must contain it after both texts are normalized: each run of white space (Python `str.split`) becomes one space, the space at the start and the end is removed, and the case is folded (Python `str.casefold`). An exchange with `reply: null` or a turn with no model text gives no finding. `detail` gives the count of model texts that the trace checked and the first 60 code points of the reply, as for `repeated_reply`. The trace takes both keys from `trace` in the manifest, with the default for a missing or a wrong value. `off` turns the check off. |
| `citation_not_read` | A source locator of a reply that no tool result of its turn contains. The check runs only if `citation_field` (section 7.1) is set. The locators are the value at that dot path in the JSON of the `reply`, with the JSON rule of `reply_not_from_model`. A string is one locator, and a list of strings gives each string. A locator with only white space does not count. A reply that is not JSON, or that has no value at the path, has no locators. A value that is not a string or a list of strings, also a JSON `null`, gives one finding with the `detail` `the value of <field> in the reply is not a locator or a list of locators`. If `citation_prefix` is set and a locator starts with it, the check removes it. A locator that is then empty or only white space does not resolve. Else the locator resolves if the `output` text of a `tool_call`, `command`, `http` or `query` item of the same turn that is not `harness_internal` and did not fail contains it, byte for byte. A failed item has an `error`, a `command` with an `exit_code` that is not 0, or an `http` item with an `exit_code` of 400 or more. The output of a failed call can repeat its input, for example the file name in an error of `cat`. Each different locator that does not resolve gives one finding, in the order of the reply. `detail` is `<locator>: no tool result of this turn contains it`, with the locator as a JSON string. With the config key `citation_evidence` `app`, a tool span of the app also resolves a locator, and `detail` is `<locator>: no tool result and no tool span of this turn contains it` (below, "Citation evidence"). The cases [`conformance/trace/citation_not_read/`](conformance/trace/citation_not_read/) and [`conformance/trace/citation_not_read_off/`](conformance/trace/citation_not_read_off/) give the forms. |
| `citation_out_of_scope` | A source locator of a reply that is not in the citation scope of its turn. The scope of a turn that asks a question of the answer key (section 7.17) is the `scope` of that answer, if it has one. The scope of each other turn is the config key `citation_scope` (section 7.1), and a turn with an empty scope is not checked. The check runs only if the test has a scope: `citation_scope` is not empty, or an answer of the key has a `scope`. The trace takes `citation_field`, `citation_prefix` and `citation_scope` from `trace` in the manifest. The locators are the locators of `citation_not_read`, with its JSON rule, and a value that is not a locator gives no finding of this check. If `citation_prefix` is set and a locator starts with it, the check removes it. Then the locator is in the scope if it is a locator of the scope, byte for byte, or if it starts with a prefix of the scope. Each different locator that is not in the scope gives one finding, in the order of the reply. `detail` is `<locator>: not in the citation scope of the question: <scope>` for the scope of an answer, or `of the test` for `citation_scope`, with the locator as a JSON string and the scope as JSON text of 200 characters at most, then `...` if it is longer. A scope that the check cannot use gives 1 finding with no turn and the `detail` `the citation scope cannot be used: <reason>`: the manifest has a `citation_scope` that is not a list of this form (`the key citation_scope of manifest.json is not valid`), or the test has a scope and no `citation_field` (`the config key citation_field is not set`). This finding fails the verdict, with any limits (section 7.14). If the answer key cannot be used, its `answer_key_missing` finding fails the verdict, and the check uses `citation_scope` for each turn. The cases [`conformance/trace/citation_scope/`](conformance/trace/citation_scope/) (a locator, a prefix and 2 locators out of the scope), [`conformance/trace/citation_scope_question/`](conformance/trace/citation_scope_question/) (a scope of one question), [`conformance/trace/citation_scope_unusable/`](conformance/trace/citation_scope_unusable/) and [`conformance/trace/citation_scope_no_field/`](conformance/trace/citation_scope_no_field/) give the forms. The case [`conformance/trace/citation_not_read/`](conformance/trace/citation_not_read/) has no scope and gives no finding of this check. |
| `citation_missing` | A reply that must have a source locator and has none. The check runs only if `citation_field` (section 7.1) is set. The trace takes `citation_field` and `citation_required` from `trace` in the manifest, and a `citation_required` that is not valid gives the default `{}`. It also takes `citation_required_json` from there: no key is `false`, and a value that is not a boolean is `true`. A reply must have a locator if the rule of `citation_required` takes it: its JSON, with the JSON rule of `reply_not_from_model`, is an object, and each dot path of the rule has its value. If `citation_required_json` is `false`, a reply that is not JSON, or whose JSON is not an object, is not checked. Thus a gate that limits `citation_missing` (section 7.15) does not check a plain-text reply. A gate that depends on this check sets the key. If it is `true`, each such reply gives one finding with its turn, with any `citation_required` rule, and the `detail` is `the reply is not a JSON object, so it has no source locator at <field>`. This includes an empty reply, a JSON list, a JSON string and a JSON number. The JSON rule takes a JSON object in a code fence or with text around it, if the part from the first `{` to the last `}` is JSON. Such a reply is a JSON object for this check, and the check does not examine the text around the object. Thus a reply with text next to an object that the rule of `citation_required` does not take gives no finding, also if `citation_required_json` is `true`. For example, `At 9. {"kind": "chat"}` gives no finding with the rule `{"kind": "answer"}`, and gives one finding with the rule `{}`, because the object has no locator. A gate that must check each reply keeps `citation_required` empty. An exchange with `reply: null` gives no finding of this check. It gives an `agent_error` finding, also if the status is 200 and a stream failed. A reply with a JSON object has no locator if the value at `citation_field` is an empty list, an empty string, a string or a list of strings with only white space, no value, or a value that is not a locator, also a JSON `null`. The locators are the locators of `citation_not_read`, and a value that is not a locator also gives its `citation_not_read` finding. Each such reply that must have a locator gives one finding with its turn, and the `detail` is `the reply has no source locator at <field>`. The cases [`conformance/trace/citation_missing/`](conformance/trace/citation_missing/) (a locator, an empty list, no value, a reply that the rule does not take, an empty string and a JSON `null`), [`conformance/trace/citation_missing_any_reply/`](conformance/trace/citation_missing_any_reply/) (no rule), [`conformance/trace/citation_missing_no_field/`](conformance/trace/citation_missing_no_field/) (no `citation_field`), [`conformance/trace/citation_missing_json/`](conformance/trace/citation_missing_json/) (`citation_required_json` with a plain text, a JSON list and a JSON string) and [`conformance/trace/citation_missing_json_off/`](conformance/trace/citation_missing_json_off/) (the same replies with no `citation_required_json`) give the forms. |
| `answer_key_mismatch` | A turn with a question of the answer key (section 7.17) and a value that does not match its answer. `detail` is `<question>: the key gives <answer>, and the reply gives <value>`, with the question as a JSON string, and each value as JSON text of 200 characters at most, then `...` if it is longer. The value is `no value` if the turn has no value. For an answer with `fields`, `detail` is `<question>: <field>: the key gives <answer>, and the reply gives <value>`, with one part for each field that does not match, in key order, joined by `; `. The cases [`conformance/trace/answer_key/`](conformance/trace/answer_key/) and [`conformance/trace/answer_key_fields/`](conformance/trace/answer_key_fields/) give the forms. |
| `answer_key_missing` | A question of the answer key (section 7.17) that no turn asked. The finding has no turn. `detail` is `<question>: no turn asked it`, with the question as a JSON string. A key that the check cannot use gives 1 finding with the reason (section 7.17). |
| `retrieval_miss` | A turn with a question of the answer key whose search calls do not have the least count of expected items in their first `k` results (section 7.17, "The retrieval check"). `detail` is `<question>: <found> of <expected> expected items in the first <k> results of <Search> (<Source>), and the key needs <least>. Not found: <items>`, `<question>: no <Search> (<Source>) call in this turn`, or `<question>: <Search> (<Source>): <reason>` for a call that the check cannot read. A finding about a call has the `harness`, the `session` and the `source` of the call. A `Retrieval` row that the check cannot use gives 1 finding with no turn and the reason (section 7.17). The cases [`conformance/trace/retrieval/`](conformance/trace/retrieval/), [`conformance/trace/retrieval_unreadable/`](conformance/trace/retrieval_unreadable/) and [`conformance/trace/retrieval_no_row/`](conformance/trace/retrieval_no_row/) give the forms. |
| `tool_error` | A tool call with an `error`. |
| `command_failed` | A command with an exit code that is not 0, or with an `error`. |
| `span_error` | A span with an `error` that gives no driver query. The driver query gives its `database_error`. |
| `backend_error` | An `http` item with an `error`, or with a status of 500 or more. |
| `model_api_error` | A `model_api` assistant message with an `error`, or with a status of 400 or more. |
| `questions_lost` | A `model_api` assistant message of a `/decisions` call with `questions_lost` (section 8.4). `detail` is `<API>: <path>: <N> questions of the request are not in the record`, or `1 question of the request is not in the record`. If `questions_lost` is `null`, `detail` ends with `the record does not have the questions of the request`. The case [`conformance/trace/model_api_decisions_cut/`](conformance/trace/model_api_decisions_cut/) gives the 3 forms, and a body with letters that are not ASCII that gives no finding. |
| `database_error` | A `query` item with an `error`. `detail` is `<database>: <name>: <error>`. |
| `proxy_call_without_span` | A proxy call in a turn has no matching OpenInference span. See section 8.10. |
| `mcp_task_unfinished` | A task with a recorded state and no recorded terminal state. The finding names its last state and gives the source and turn of that observation. |
| `replay_changed` | A changed turn of a recorded replay (section 7.10), with the diff rule of `nookku replay`. The check runs only if the manifest has `replay`, and it compares the tap of the test with `base/tap.jsonl` and the turns of `base/relay.jsonl`. `detail` is `the reply is not the same as the reply of the base test <id>`, `the base test <id> has no turn <n>`, or `the base test <id> has turn <n>, and this test does not`. A finding of the last form has no turn, because the test has no such turn. If a record is not valid, the check gives 1 finding with no turn: `the replies cannot be compared with the base test <id>: <error>`. |
| `replay_miss` | A row of a player with a `replay.miss` (section 7.10). `detail` is `<file>: <name>: <method> <path>: <miss>`. The turn is the turn of its `started`. |
| `replay_record_changed` | A change of a declared app record of a recorded replay (section 7.23). |
| `replay_record_no_data` | A row or a field of the compared records with no data in the test and in its base test (section 7.23). |
| `unseen_call` | A call of the app that no proxy saw (section 7.11). The check runs only if the manifest has `egress` with `proxies`. A call is a span or a log of the app (`harness` `otel`) with one of these attributes of the OpenTelemetry semantic conventions: `url.full` or `http.url` (an HTTP call), `db.system.name` or `db.system` (a database call), or `mcp.method.name` (an MCP call). A span or a log with `http.route`, `http.target` or `url.path` is a call to the app, not a call of the app, so it is not a call. The address of an HTTP call is the host and the port of its URL, with port 80 for `http` and 443 for `https`. The address of another call is `server.address` and `server.port`, or `server.address` alone if it has no integer port. If a call has no `server.address`, the check reads `net.peer.name` and `net.peer.port` of the old semantic conventions in the same way. Many driver instrumentations write only these by default. The host is in lowercase. A call to the address of a proxy in `proxies`, or of the OTLP receiver in `receiver`, is seen. A database call can also be seen because of a database with `record: driver`, because its span is in the trace as a driver query. A span does not name the database of the answer, so the check compares the system of the span with the `kind` of the database. The system and the kind are in lowercase, and the kind `postgres` is the system `postgresql`, `sqlite3` is `sqlite` and `mongo` is `mongodb` ([`SYSTEMS`](src/nookku/discovery.py)). If no database with `record: proxy` has the same system, each call of that system is seen. Else only a call of that system to the `host:port` of the `address` of the driver database is seen. If the address has a `/database` part, the call is seen only if its `db.namespace` (or `db.name`) is that database. The address of a driver database is not a proxy, so an HTTP call or an MCP call to it is not seen. Thus a call around a Postgres proxy, also to a database on the same server as a driver database, and a call of a system that no driver database has, still give a finding. An MCP call with no network address is seen if the answer has at least 1 `stdio` MCP server, and each `stdio` MCP server of the answer has the value `stdio` in `proxies` (section 7.12). A span does not name its server, so 1 `stdio` server with no wrapper makes each of these calls unseen. Each other call gives a finding, also a call with no address. `detail` is `HTTP <URL with no user, query or fragment>` (or `HTTP (a URL that does not parse)` for a URL with no address that the URL parser can read, for example `http://[`), `database <system>` or `MCP <method>`, then ` at <address>` or ` at no network address`, then `: no proxy saw this call`. |
| `driver_without_span` | A database with `record: driver` of the egress answer (section 7.11) that covers no database span of the app, with the rule of the driver queries (section 8.4). The instrumentation of its driver sent no span, or the app did not call the database. A span that 2 driver databases cover counts for both. A test with no egress answer gives no finding. The finding has no turn. `detail` is `<name>: no database span of its driver`. The case [`conformance/trace/driver_trace_gaps/`](conformance/trace/driver_trace_gaps/) gives one. |
| `other_without_span` | An other part with `record: driver` of the egress answer (section 7.11) that no span of its client covers. A span of the app covers the part if its `messaging.system` is the `kind` of the part, with no difference of case, or, for the kind `http`, if it is an HTTP client call (the attribute `url.full` or `http.url`). A span with a server attribute (`http.route`, `http.target` or `url.path`) is a call to the app, so it covers no part. The instrumentation of the client sent no span, or the app did not call the part. A test with no egress answer gives no finding. The finding has no turn. `detail` is `<name>: no span of its client`. The case [`conformance/trace/other_trace/`](conformance/trace/other_trace/) gives one. |
| `egress_not_in_discovery` | A host of the egress spans that the egress answer does not have (section 8.8). |
| `egress_denied` | An egress span with the result `denied` (section 8.8). |
| `ingress_without_exchange` | A request that the ingress sent to the app, with no exchange of the tap record (section 8.12). |
| `ingress_refused` | A request that the ingress refused (section 8.12). |
| `model_error` | A line of a Codex session file of type `event_msg` with a payload of type `task_complete` and an `error` that is not `null`. Codex writes it when a turn of the harness ends with a model error. The reader does not make an item from it, and it still counts the line as a line that it does not keep (section 8.4). The turn is the turn of the line's `timestamp` (section 8.3). If the error is an object with a `message` string, `detail` is `<class>: <message>`, for example `server_overloaded: Selected model is at capacity. Please try a different model.`. The class comes from `codex_error_info`. If it is a string, the class is the string. If it is an object with 1 key, the class is the key. If the value of the key is an object with an integer `http_status_code`, ` (status <code>)` follows the key, for example `http_connection_failed (status 503)`. Else the error has no class, and `detail` is only `<message>`. If the error is a string, `detail` is the string. For another error, `detail` is the JSON of the error. The finding has `harness`, `session` and `source` (the file and the line). |
| `turn_without_model` | A turn with no `message`, `tool_call` or `command` item that is not an `mcp` item. This check runs only if a session reader kept at least 1 item. |
| `item_between_turns` | An item with `turn: null` and a `ts` at or after the start of turn 1. An item before turn 1, for example a model call when the app starts, is not a finding. A driver query and its span are 1 call, so only the span gives a finding. An item of an OpenInference export (section 8.10) is not a finding, because an export can cover the full time of the test. |
| `otel_tool_not_in_session` | A harness `tool_result` log with no tool call in its session items. These are the items of the session of the event (section 8.2). If no item of the same harness has that session, they are the items of each session of the same harness. **Id rule.** If a Claude Code event has a `tool_use_id` and one of these tool calls has the `id` of its `tool_use` block, only a tool call with the same id matches, in any turn. If a Codex event has a `call_id` and the session file has ids, only a call with the same id and the same tool matches, in any turn. The id has a layer. For the outer `exec` tool, it is the `call_id` of a `response_item` row (`function_call`, `custom_tool_call` or `local_shell_call`). For a command, MCP or dynamic tool, it is the `id` of the completed `CommandExecution`, `McpToolCall` or `DynamicToolCall` item. A command item matches an `exec_command`, `shell` or `local_shell` event. The trace counts the `response_item` rows in `ignored`, and they give no item. codex-cli 0.169.0 gives these ids ([data](proofs/spikes/codex-tool-ids.json), [method](scripts/spike_codex_tool_ids.py)). **Else** a tool call of the same tool in the same turn matches. The tool is the `mcp_tool_name` of `tool_parameters`, or `tool_name` (Claude Code), or `tool_name` (Codex). If the event and the tool call both have an input object, the inputs must agree: the same keys, the same list lengths and equal values. The event can cut a string: a string of the event that is shorter than the string of the tool call agrees if the string of the tool call starts with it, after the trace removes a cut mark `...` or `…` at its end. For a Codex `exec_command`, `shell` or `local_shell`, any `command` item matches. The trace does not write the tool use id or the call id to `trace.jsonl`. |
| `server_not_from_app` | An MCP server in a Claude Code session file (section 8.4) that the MCP configuration of the app cannot give: a claude.ai connector of the account (a name that starts with `claude.ai ` or `claude_ai_`), or a server of a plugin (a name that starts with `plugin:` or `plugin_`). An app that loads a plugin itself also gets this finding for the servers of that plugin. The check does not find a server from a settings file or from `.mcp.json`, because its name does not show where it comes from. The finding has `harness`, `session` and `source` (the file and the first line that names the server). |
| `session_inferred` | A model session with `inferred: true`. |
| `version_untested` | A session file from a harness version that `proofs/trace/` does not cover. The tested versions are Claude Code 2.1.286 ([data](proofs/trace/results-2.1.286.json)), 2.1.292 ([data](proofs/trace/results-2.1.292.json)), 2.1.293 ([data](proofs/trace/results-2.1.293.json)), 2.1.294 ([data](proofs/trace/results-2.1.294.json)), 2.1.295 ([data](proofs/trace/results-2.1.295.json)), 2.1.296 ([data](proofs/trace/results-2.1.296.json)), 2.1.299 ([data](proofs/trace/results-2.1.299.json)), 2.1.300 ([data](proofs/trace/results-2.1.300.json)), 2.1.301 ([data](proofs/trace/results.json)) and 2.1.332 ([data](proofs/trace/results-2.1.332.json)), and codex-cli 0.160.0 ([data](proofs/trace/results-0.160.0.json)), 0.162.1 ([data](proofs/trace/results-0.162.1.json)) and 0.169.0 ([data](proofs/trace/results.json)). The method is [scripts/proof_trace.py](scripts/proof_trace.py). If a reader finds no version in the file, the version is `unknown`. If the file is not in the test folder, the version is `null`, and this check does not run. |
| `missing_trace_point` | A trace point of the app spec that did not occur in a turn where it must occur. The trace points are `trace_points` in the manifest (section 7.2). The trace checks a trace point only if its `Source` is `session`, `backend`, `model_api` or `otel`, and its `When` has one of the forms below. The trace removes each backtick, the white space at the start and the end, and one `.` at the end. The case of the words does not matter. `Each turn`: each turn needs 1 item. `Turn N`, with `N` 1 or more: turn `N` needs 1 item, and a test with fewer turns needs none. `Each <tool> tool call`: each turn needs 1 item for each tool call of `<tool>` in that turn, from a session file, that is not `harness_internal` (section 8.5). `<tool>` is the tool name of the item, or for an MCP tool also `mcp__<server>__<tool>`. A `Turn N` with more than 9 digits is not a known form. An item of the trace point is: for `session`, a `tool_call` item of a session file with the tool `Name` (the tool name, or `mcp__<server>__<tool>` for an MCP tool), or a `message` item of a session file with the role `Name`; for `backend`, an `http` item with `<backend> <method> <path>` equal to `Name`; for `model_api`, an `assistant` `message` item of `model_api.jsonl` of the API `Name`, one for each call (a harness call and a call of another path give no item, section 8.4, so they do not count); for `otel`, a `span` or `log` item of the app (`harness` `otel`) with the name `Name`. An item counts only in its turn. An item after the reply has no turn (section 8.3), so it counts for no turn. Each turn with fewer items than it needs gives one finding. `detail` is `<Name> (<Source>): <found> of <needed> items in this turn. When: <When>`, with ` for <needed> <tool> tool calls` before ` in this turn` for the third form (` tool call` if `<needed>` is 1), and the `When` with no backticks. In `trace_points` of `findings.json`, `needed` is the count of items that all turns of the test need, or `null` if the trace does not know the form of the `When`. `checked` is `true` if `needed` is 1 or more. Thus a `<tool>` that no tool call has, or a `Turn N` after the last turn, gives `checked: false` and no finding. The case [`conformance/trace/trace_points_toy_shop/`](conformance/trace/trace_points_toy_shop/) gives each form, and [`conformance/trace/trace_points_edges/`](conformance/trace/trace_points_edges/) gives the edge cases. |
| `trace_points_unread` | A part of the app spec that the trace does not check. One finding for each part in `trace_points_unread` of the manifest (section 7.2), with no turn. `detail` is `<file> line <line>: <problem> The trace does not check it.` The trace gives 200 of these findings at most. If the manifest has more parts, the 200th finding has the `detail` `<count> more records of trace_points_unread.` If the check of the trace points fails, the trace also gives one finding with the `detail` `The trace could not check the trace points: <error type>.`, and the other checks still run. The case [`conformance/trace/trace_points_edges/`](conformance/trace/trace_points_edges/) gives 2 parts. |
| `action_without_approval` | An action of a row of the approvals (section 7.18) with no approval before it in its turn. `detail` is `<Action> (<Source>): no approval before it in this turn. Approval: <Approval> (<By>)`. For an action in no turn, `detail` is `<Action> (<Source>): the action is in no turn, so it has no approval. Approval: <Approval> (<By>)`. The finding has the `harness`, the `session` and the `source` of the action. In one turn, the findings are in the order of the rows, and then of the items. Approvals that the check cannot use give 1 finding with no turn (section 7.18). |
| `call_cut` | A call of a turn that started before a second message came during that turn, and that has no result (section 8.3). The check reads the items of turn `during` of each second message with a `ts` that is the `started` of the second message or less. A call with no result is an `http` item with `exit_code` `null`, or a `tool_call` or `query` item of a Claude Code session file, of `mcp.jsonl` or of `database.jsonl` with no `result_line` in its `source`. A Codex session file gives an item only for a call that ended, and a driver query and a span have no `result_line`, so the check does not find these. `detail` is `<name>: no result. The call started before the message of turn <n>, which came during this turn`. `<name>` is the tool name, or `<session>: <name>` for an `http` or a `query` item. The finding has the `harness`, the `session` and the `source` of the call. The record does not show why a call has no result. The call also gives its `tool_error`, `backend_error` or `database_error` finding. |

Each finding has `check`, `turn` and `detail`. A finding about an item also has `harness`, `session` and `source`. The findings are sorted by check, in the order of the table, then by turn, and then in the order of the items. In one turn, the `missing_trace_point` findings are in the order of the trace points. A finding with no turn comes after the findings with a turn.

**Citation evidence.** A read in the process of the app gives no record, so no tool result has its locator ([ADR 0004](docs/contributing/adr/0004-in-process-agent.md)). The config key `citation_evidence` (section 7.1) selects the evidence that resolves a locator in the `citation_not_read` check. The manifest records it in `trace` only if it is `app`. A manifest with no such key, or with another value than `app`, has the value `record`. This is the value with the most findings.

| Evidence | Writer | What a resolved locator shows |
|---|---|---|
| `record` | A proxy, or the session file of a harness. | Bytes with this locator went from the tool to the app or to its model in this turn. |
| `app` | The app. | The app says that a tool gave it this locator in this turn. |

With `record`, the check has the rule of the table and the result of Nookku 1.2.0, and `findings.json` has no key `citations`. With `app`, the check first uses the rule of the table. A locator that no tool result resolves then resolves if the result text of a tool span of the same turn contains it, byte for byte, after the same `citation_prefix` rule. A tool span is a `span` item with the `harness` `otel` whose attribute `gen_ai.operation.name` is the string `execute_tool`. A span of a harness, a driver query and a span of `openinference.jsonl` are not tool spans. The turn of a span is the turn of its start time (section 8.3), so a span of another turn or of no turn resolves nothing. The check reads these attributes:

| Attribute | Rule |
|---|---|
| `gen_ai.operation.name` | It must be `execute_tool`. |
| `gen_ai.tool.call.result` | The result text. A string is the text. Each other value that is not `null` is its JSON text, with no white space between its parts and with each character that is not ASCII as it is. A span with no such attribute, or with `null`, has no result text. |
| `error.type`, and the status of the span | A span with the attribute `error.type`, with any value, or with the status code 2 does not resolve a locator. The result of a failed call can repeat its input. |
| `gen_ai.tool.name` | The `name` of the evidence row, if it is a string. |

The names are those of release v0.1.0 of the OpenTelemetry [GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/execute-tool.md), which ADR 0004 examined. These names have the status Development. A later release can change a name, and this rule keeps the names of the pinned release. The export of section 8.11 has its own pin. An instrumentation sends `gen_ai.tool.call.result` only if the app turns it on, or if the app writes the span itself.

An app with a defect can send a wrong span, for example a span that it makes from the reply and not from the read. Then the check passes. Thus `app` evidence finds an honest defect, for example a model that cites an article that the app did not read. It does not find an app that makes a false statement. `app` evidence changes only the `citation_not_read` check. It removes no finding of another check.

With `app`, `findings.json` has the key `citations`: a list with one object for each different locator of each reply, in the order of the turns and then of the reply. A reply whose value is not a locator or a list of locators has no row.

| Field | Type | Meaning |
|---|---|---|
| `turn` | integer | The number of the turn, from 1. |
| `locator` | string | The locator, as the reply has it. |
| `evidence` | string or null | `record` if a tool result resolves the locator. Else `app` if a tool span resolves it. Else `null`. |
| `source` | object or null | The `source` of the first item of `trace.jsonl` that resolves the locator with that evidence, as its row has it: the `file` and the `line` of the record, for example `otel.jsonl` and the line of the span. `null` if `evidence` is `null`. |
| `name` | string or null | The `name` of that item for `record`. For `app`, the value of `gen_ai.tool.name` if it is a string. Else `null`. |

Each row with the `evidence` `null` has one `citation_not_read` finding with the same turn and locator. `verdict.json` gives the count of the rows with the `evidence` `app` (section 7.14, `citation_evidence`). In the untrusted entry mode, a span comes from the entry, so `app` evidence is entry-supplied (section 7.15, "Evidence of an untrusted entry"). The cases [`conformance/trace/citation_evidence_app/`](conformance/trace/citation_evidence_app/) and [`conformance/trace/citation_evidence_default/`](conformance/trace/citation_evidence_default/) have the same records, with and without the key. The case [`conformance/verdict/citation_evidence/`](conformance/verdict/citation_evidence/) gives the verdict.

**Checks with no source.** Some checks read a record that a test does not always have. Such a check then gives no finding, and a count of 0 does not show that it passed. `findings.json` has the key `no_source`: a list with the name of each check of the table below that had no source to read, in the order of the table of the findings. The list can be empty. The key changes no count and no verdict. A check that is off is not in the list.

A source is a record of the test folder. `findings.json` shows each one: a session with items is an entry of `sessions` with an `items` of 1 or more, and each other record is its key (`backend`, `model_api`, `mcp`, `database`, `otel`, `gateway`, `openinference`), which is `null` or absent for a test with no such record.

| Check | The check is in the list if the test has none of these |
|---|---|
| `entry_failed` | A valid `entry_exit` object in the manifest (section 7.2). The check is not in the list if the manifest has no key `entry_exit`, from Nookku 1.3.0 or older. |
| `reply_not_from_model` | A session with items, `model_api.jsonl`, `gateway.jsonl`. The check is off if `model_reply_match` is `off`. |
| `citation_not_read` | A session with items, `backend.jsonl`, `model_api.jsonl`, `gateway.jsonl`, `mcp.jsonl`, `database.jsonl`. With `citation_evidence` `app`, also `otel.jsonl`. The check is off if `citation_field` is empty. |
| `tool_error` | A session with items, `model_api.jsonl`, `gateway.jsonl`, `mcp.jsonl`. |
| `command_failed` | A session with items. |
| `backend_error` | `backend.jsonl`. |
| `model_api_error`, `questions_lost` | `model_api.jsonl`, `gateway.jsonl`. |
| `database_error` | `database.jsonl`, `otel.jsonl`. A driver query comes from a span. |
| `proxy_call_without_span` | `openinference.jsonl`. |
| `unseen_call` | `otel.jsonl`. The check is also in the list if the manifest has no `egress` with `proxies`, because it does not run then. |
| `model_error` | An entry of `sessions` with the `harness` `codex` and a `version` that is not `null`. The trace read the file of that session. |
| `turn_without_model` | A session with items. |
| `call_cut` | A session with items and the `harness` `claude-code`, `backend.jsonl`, `mcp.jsonl`, `database.jsonl`. |

Each other check is never in the list. The table has the checks of [ADR 0004](docs/contributing/adr/0004-in-process-agent.md), question 5, whose result gives no other sign of the missing record. Thus the list is not a full list of the checks with nothing to read: `span_error` and `otel_tool_not_in_session` also read `otel.jsonl`, `mcp_task_unfinished` reads `mcp.jsonl`, and they are not in the table. A check of the list can still have findings: with `citation_evidence` `record`, the offline toy shop gives a `citation_not_read` finding for each locator, and the list names the check. The list is about the full test. A check that has a source can still have a turn with nothing to read. The case [`conformance/trace/no_source/`](conformance/trace/no_source/) gives a test with no model record.

### 8.7 Performance

`performance.json` gives the time, the model calls and the tokens of each turn. The evaluation compares them with the `Limits` of the app spec ([docs/reference/app-spec.md](docs/reference/app-spec.md#limits)). It is one JSON object (0.1). The writer writes each lone surrogate in a string as its escape text (section 2). It has these fields:

| Field | Type | Meaning |
|---|---|---|
| `v` | string | `"0.1"` |
| `test` | string or null | The test id from the manifest. |
| `unknown` | string or null | Why the records cannot give each model call of the app, or `null` if they can. The reasons are below. |
| `outside_turns` | integer or null | The count of calls in no turn window, for example a call after the last reply. No turn counts them. `null` if `unknown` is not `null`. |
| `turns` | list | One object for each turn of section 8.3, in the order of the turns. |

Each turn has these fields:

| Field | Type | Meaning |
|---|---|---|
| `turn` | integer | The number of the turn. |
| `seconds` | number or null | `ts` minus `started` of the `exchange` row, rounded to 3 decimals: the time from the message to the reply that the tap measured. `null` for a row with no `started` (0.1). |
| `first_part_seconds` | number or null | Present when the tap records streamed parts (section 2.1). The time to the first observed part. |
| `model_calls` | integer or null | The count of model calls in the turn. `null` if `unknown` is not `null`. |
| `input_tokens` | integer or null | The sum of the input tokens of the calls of the turn, with the cached tokens. `null` if a call of the turn has no input tokens, or if `unknown` is not `null`. |
| `output_tokens` | integer or null | The sum of the output tokens of the calls of the turn. `null` if a call of the turn has no output tokens, or if `unknown` is not `null`. Thus a turn can have its input tokens and no output tokens, or the opposite. |
| `no_usage` | integer or null | The count of calls of the turn with no input or no output tokens. `null` if `unknown` is not `null`. |
| `sources` | list or null | One object for each model session, each model API and each gateway key alias that has a call in the turn, sorted by `harness` and then `session`: `harness` and `session` as in section 8.2, and `model_calls`, `input_tokens`, `output_tokens` and `no_usage` of its calls. `null` if `unknown` is not `null`. |

A value that the records do not hold is `null`, never 0. A count is an integer from 0 to 2^53 - 1. A token value of a record that is not such an integer is not known. A sum above 2^53 - 1 is not known. A turn with no call has `model_calls` 0, `input_tokens` 0 and `output_tokens` 0: the records show no call.

A call is in turn `n` if its time is in the window of turn `n` (section 8.3). The calls come from these records:

- **Claude Code** session file. Each line of type `assistant` that has a `message` and no `isMeta` belongs to a call. Claude Code writes one line for each content block of a message, and each line has the same `message.id` and `usage`. Thus the lines with one `message.id` are one call, else the lines with one `requestId`, else one line is one call. A message with the `model` `<synthetic>` is not a call: Claude Code writes it itself, for example after an API error. The time of a call is the `timestamp` of its first line. Its usage is the `message.usage` of its last line. The input tokens are `input_tokens` plus `cache_creation_input_tokens` and `cache_read_input_tokens` (0 if a key is not there or is `null`).
- **Codex** rollout file. Each line of type `event_msg` with a payload of type `token_count` and an object `info.last_token_usage` is one call. A line with the same `info.total_token_usage` as the call before it is a repeat, not a call. Its time is the `timestamp` of the line. The tokens are `input_tokens` and `output_tokens` of `last_token_usage`. Codex counts the cached tokens in `input_tokens`.
- **Direct calls**: each `model_api` assistant message of `trace.jsonl` (section 8.4) is one call, with the turn and the time of the item. The tokens come from `usage` of its `input`. For the API `anthropic`, the rule of Claude Code applies. For another API, the tokens are `prompt_tokens` and `completion_tokens` (Chat Completions), else `input_tokens` and `output_tokens` (Responses). These include the cached tokens. A call with `cut` in its `input` has no usage: a cut result can hold the usage of the start of the response only. The count of direct calls trusts the egress answer (section 7.11). A proxy records the calls to each API of `model_apis` only. If the app also calls an API that the answer does not name, no record holds that call, and the count is too low. The summary does not read the `unseen_call` findings (section 8.6): such a finding can name a call to a backend or to a database, and a span does not say if its URL is a model API. The evaluation reads these findings.
- **Gateway calls**: each `gateway` assistant message of `trace.jsonl` (section 8.9) is one call, with the turn and the time of the item. `harness` is `gateway` and `session` is the key alias. The tokens come from `usage` of its `input`, with the rule of direct calls. LiteLLM can store the usage of a Messages call in the Chat Completions form. Thus the rule of Claude Code applies only to a call with the path `/v1/messages` and a usage with no `prompt_tokens` and no `completion_tokens`. A call with `cut` in its `input` has no usage. The trace has no item for a gateway call that is also a direct call, and no item for a gateway call of a harness (section 8.9). Thus no call is counted 2 times.

A call of a harness that the model API proxy saw (section 7.7), or that the gateway logged (section 8.9), is not a second call. It is a call of the harness session, and its session file has it. The performance proof ([docs/results.md](docs/results.md#time-and-tokens-of-each-turn)) measured this for the Agent SDK session of the full toy shop: in each of 2 runs, the proxy saw 6 harness calls, and the session file gave 6 calls ([plugin-claude-code.json](proofs/performance/plugin-claude-code.json), [hooks-claude-code.json](proofs/performance/hooks-claude-code.json), keys `model_api.harness_calls` and `performance`). Nookku does not compare the 2 counts, because a harness can make a call that it does not write in the session file.

`unknown` is the first of these reasons, in this order:

| Reason | Text |
|---|---|
| A model session of the manifest has no reader or no file in the test folder. | `the model session <session> (<harness>) has no session file` |
| The manifest has no egress answer with a `model_apis` list (section 7.11). The model API proxies start only from this answer, so no record holds the direct model calls of the app. A test of nookku 0.5.1 or earlier has no egress answer. | `the test has no egress answer, so no proxy recorded the direct model calls` |
| The manifest has no model session, and the test folder has no `model_api.jsonl` and no `gateway.jsonl`. | `the test has no model session and no model_api.jsonl` |
| The test folder has `model_api.jsonl` or `gateway.jsonl`, and no `trace.jsonl`. `<file>` is the first of the 2 files that the folder has. | `the test folder has <file> and no trace.jsonl` |
| `model_api.jsonl` or `gateway.jsonl` has a harness call of a harness with no model session in the manifest. A call of `gateway.jsonl` is a harness call by the rule of section 8.9. `model_api.jsonl` comes first. | `<file> has <n> call(s) of <harness>, and no session file of it` (`1 call` or `<n> calls`) |
| A session file gives no call, but the trace has a reply, a tool call or a command of that session. | `the session file of <session> has model items and no model call` |

The cases in [`conformance/performance/`](conformance/performance/) give the input records and the expected `performance.json`. The Codex rule is checked with a real Codex app session. The [data](proofs/performance/codex-app.json) records the tested Codex version, the usage notifications, the rollout usage and the checks. The [method](scripts/proof_codex_performance.py) compares each turn of `performance.json` with the app-server usage notifications. It records the count of repeated totals; the conformance cases check the repeat rule when the real session has no repeat.

### 8.8 Egress spans

A test that runs in a Koodam Workspace can also have the egress spans of Koodam. The Koodam egress proxy writes 1 span for each external call of an Agent pod or a Workspace pod. The proxy is outside the pod, so a call that goes around the proxies of nookku (section 7.11) still has a span. The span contract is `docs/egress-spans.md` in Koodam. The reader is [`src/nookku/egress_spans.py`](src/nookku/egress_spans.py). It reads version 1 and version 2 of the contract.

**The versions.** A span of version 2 has `"v": 2`. Version 2 changes 3 fields of version 1. The other fields do not change.

| Field | Version 1 | Version 2 |
|---|---|---|
| `claimedRun`, `claimedUser` | The values of the `X-Koodam-Run` and `X-Koodam-User` headers that the pod sent. | Not there. |
| `claimed` | Not there. | A boolean: `true` if the pod sent an `X-Koodam-Run` or an `X-Koodam-User` header. The span does not hold the value. |
| `path` | The path of an `http` span and of an `llm` span. | The path of an `llm` span only. An `http` span has no `path`. |

The reader and the checks use none of these fields. Thus a span of version 1 and the same span of version 2 give the same counts and the same findings. 1 file can hold spans of both versions.

**The input.** The Workspace pod gets no access to the spans. Thus the tester exports them outside the pod after the test, for the time of the test, and gives the file to the trace:

```sh
koodam trace <workspace> --json --since <start> --until <end> > spans.jsonl
nookku trace [TEST] --egress spans.jsonl
```

`nookku trace` first checks the seal (section 7.4). Then it reads the file with the rule below. If the rule stops the read, `nookku trace` copies nothing, prints the error and exits with 2. Else it copies the bytes of the file to `egress.jsonl` in the test folder, builds the trace, and writes the SHA-256 of `egress.jsonl` to the seal and to the copy. The new file replaces the name `egress.jsonl`, so a symlink at that name does not change its target. A later `nookku trace` reads the copy. If the build fails after the copy, for example because `tap.jsonl` is not valid, the seal still gets the SHA-256 of `egress.jsonl`.

**The rule.** Each line is 1 JSON object. The reader splits the file on `\n` only. A file that is not UTF-8 stops the read. For each line:

1. A blank line is counted as `blank`. A line that is not a JSON object is counted as `invalid_json`.
2. The version of the span is its `v`, or 1 if it has no `v`. A number above 2 stops the read with the error `line <n>: the span has the contract version <v>. This nookku reads version 1 and version 2 only (SPEC.md section 8.8). Use a nookku that reads version <v>.`, also for a span outside the window. A later version can give a field a new meaning.
3. A span of version 1 or version 2 needs a `time` (RFC 3339, with a fraction of any length) and a string `result`. Another span, for example a `v` that is a string, `true` or `1.5`, is counted as `invalid`. The reader ignores each field that it does not know.
4. A span outside the window of the test is counted as `outside_window`. The window is from `started` to `ended` of the manifest, both ends included. A bound that is not a number is open.
5. A span of the kind `llm` is counted as `llm`. It is a model call of the harness through the gateway of Koodam.
6. The host of a span is its `host`, else its `sni`, with no port, in lowercase and with no `.` at the end. A span with a host in `egress_ignore` (section 7.1, the value of `trace` in the manifest) is counted as `egress_ignore`. The check of the host uses the same form for each value of `egress_ignore`.
7. The reader keeps each other span, also a span of a kind that it does not know. A span with no host and no SNI is kept with no host.

`egress` in `findings.json` has `file` (`egress.jsonl`), `rows` (the count of lines that are not blank), `spans` (the count of kept spans), `hosts` (each host of the kept spans, sorted) and `ignored` (the count of each reason above). The trace writes no item to `trace.jsonl` from a span. 1 span of a `connect` or `tls` connection can hold many requests, and its time is the start of the connection.

**The checks.** The checks read `result`, never `reason`: `reason` is free text, and Koodam can add new reasons in version 1 and in version 2.

- `egress_not_in_discovery`: 1 finding for each host of the kept spans that the egress answer of the manifest (section 7.11) does not have. The match is by host, not by call. The hosts of the answer are the hosts of each `url` of `model_apis`, `backends` and `mcp_servers`, and of each `address` of `databases` in the form `host:port` or `host:port/database`. A model API with the `url` `null` has the host of the default URL of its API, for example `api.anthropic.com`. A part of `other` has no host. A test with no egress answer gives no finding. The finding has no turn. Its `source` is the first span of the host. `detail` is `<host>: <n> spans, and the egress answer has no part with this host`, or `1 span`.
- `egress_denied`: 1 finding for each kept span with the result `denied`. The turn is the turn of its `time` (section 8.3). `detail` is `<kind> <host> port <port>: denied (<reason>)`. `<host>` is `no host` for a span with no host. The text ` port <port>` and the text ` (<reason>)` are not there if the span has no such string.

Each finding has `harness` `egress`, `session` (the host, or `""`) and `source` (`egress.jsonl` and the line of the span). The cases [`conformance/trace/egress_spans/`](conformance/trace/egress_spans/), [`egress_spans_no_answer/`](conformance/trace/egress_spans_no_answer/), [`egress_spans_version_two/`](conformance/trace/egress_spans_version_two/) and [`egress_spans_version_three/`](conformance/trace/egress_spans_version_three/) give each finding, a span outside the window, an ignored host, a span with no `v`, spans of version 1 and version 2 in 1 file, an `http` span of version 2 with no `path`, and a span of version 3.

**The limits.** In a Koodam Workspace, only TLS on port 443 with SNI and HTTP on port 80 reach an external name. A TLS client with no SNI is denied. An external Postgres database, or an app at a private address, needs `workspace.networkPolicy.extraEgress`, and that traffic has no span. A call inside the pod, for example from the app to a proxy of nookku, has no span. Thus the spans show the calls of the proxies of nookku to the upstream hosts, and each call of the app around them.

### 8.9 Gateway logs

An app can get its model key from a LiteLLM gateway. Then the spend logs of the gateway have each model call of that key. In a Koodam cluster, each Agent has 1 gateway key with the alias `kd-<agent uid>`, and a Workspace can have a key with the alias `ws-<namespace>-<name>-<hash8>`. A test in a Workspace can have its own key with the alias `tk-<test id>-<uid8>` (section 7.16). The manifest records it in `test_key`. The tester gives the alias to Nookku. The match uses the key alias and the time window of the test.

`nookku trace [TEST] --gateway SOURCE --key-alias ALIAS [--key-alias ALIAS] [--gateway-tag TAG] [--gateway-skew SECONDS]` reads the logs and writes `gateway.jsonl` in the test folder. Then it builds the trace. `--gateway` needs 1 or more `--key-alias`, and the opposite. `--gateway-tag` and `--gateway-skew` need `--gateway`. Else the command exits with code 2. Nookku sends nothing to the gateway except the read of its logs.

1. If the test has a seal, the command checks it first (section 7.4). If the seal is broken, it reads no log and changes no file.
2. The test must have `started` and `ended` in the manifest. Else the command stops with `the test has no start or no end time. End the test first.`
3. It reads the logs from `SOURCE`:
   - An `http` or `https` URL is the base URL of the gateway API. The command sends `GET <base>/spend/logs?start_date=<day>&end_date=<day>&summarize=false`, with the UTC day of `started` and the UTC day after `ended`, on the clock of the gateway: each time plus the skew (see **Clock**). The header is `Authorization: Bearer <key>`, with the key from the variable `NOOKKU_GATEWAY_KEY`. The command refuses a URL with a query, a URL that is not valid, and an empty key. It sends the key only over `https`, or over `http` to a loopback host: `localhost`, a name that ends with `.localhost`, or a loopback IP address. It refuses each other `http` URL before it sends a request, because the key would go over a network as plain text. It does not follow a redirect, so the key goes to no other URL. The wait is 60 seconds.
   - Any other `SOURCE` is a file: the output of `GET /spend/logs`.
   - The logs are a JSON list, an object with a `data` list (`GET /spend/logs/v2`), or one JSON object on each line. The command reads at most 256 MiB, a chosen limit, because it holds all of the logs in memory.
4. It keeps a log if all of these are true. Else it counts the log in `skipped` by the first reason that applies:
   - `not_a_log`: the log is a JSON object.
   - `other_key`: `metadata.user_api_key_alias` is one of the `--key-alias` values.
   - `outside_test`: `startTime` minus the skew is from `started` to `ended` of the manifest, both ends included. A time with no zone is UTC.
   - `no_tag`: with `--gateway-tag`, `request_tags` has the tag.
5. It writes `gateway.jsonl`: a `source` row, then a `call` row for each kept log, sorted by `started`.
6. It builds the trace. If the test has a seal, it writes the SHA-256 of `gateway.jsonl`, `trace.jsonl`, `findings.json` and `performance.json` to the seal and to the copy. If the build fails after the read, for example because `tap.jsonl` is not valid, the seal still gets the SHA-256 of `gateway.jsonl`, as for `egress.jsonl` (section 8.8).

If the command cannot read the logs, it prints `nookku: the gateway logs were not read: <reason>`, exits with code 2, and changes no file. A later `nookku trace` with no `--gateway` reads `gateway.jsonl` again.

**Clock.** The window uses the clock of the computer that ran the test. `startTime` and `endTime` use the clock of the gateway. `--gateway-skew SECONDS` gives the clock of the gateway minus the clock of the test computer, for example `2.5` if the gateway clock is 2.5 seconds ahead. The default is 0. The command subtracts the skew from each time of a log, so `gateway.jsonl` holds each time on the clock of the test computer. The skew must be a number of seconds from -86400 to 86400, a chosen limit. Else the command stops with `the gateway skew <value> is not valid` and the rule of a log that cannot be read. If the skew is wrong by more than the time from the start of the test to the first call, the first call can show as `outside_test`. Compare the `kept` count with the count of model calls that you expect. The case [`conformance/gateway/skew/`](conformance/gateway/skew/) gives a gateway clock 5 seconds ahead.

**Tags.** LiteLLM 1.104.2 keeps the tags of a request in `request_tags`: the `metadata.tags` of the body, and the `x-litellm-tags` header. It also adds a `User-Agent: <agent>` tag. Thus an app can send a tag, and `--gateway-tag` keeps only its calls. The model API proxies of Nookku (section 7.7) add no tag. They forward each byte. The [data](proofs/gateway/results.json) records the LiteLLM version, the tags, the counts of each read and the checks. The [method](scripts/proof_gateway.py) starts LiteLLM and Postgres in Docker with a toy model, so it uses no model. A toy app makes calls with 2 keys, before the test and in 2 turns. Then the method reads the logs from the API and from a file.

`gateway.jsonl` has these rows. Each row has `v: 1` and `gateway: "litellm"`.

| Field | Row | Meaning |
|---|---|---|
| `type` | both | `source` or `call`. |
| `source` | `source` | The URL with no user, no password and no query, or the name of the file. |
| `key_aliases` | `source` | The `--key-alias` values. |
| `tag` | `source` | The `--gateway-tag` value, or `null`. |
| `window` | `source` | `[started, ended]` of the manifest. |
| `skew` | `source` | The `--gateway-skew` value in seconds, or `0.0`. |
| `read` | `source` | The Unix time of the read. |
| `kept` | `source` | The count of `call` rows. |
| `skipped` | `source` | The count of the skipped logs, by reason. |
| `request_id` | `call` | The `request_id` of the log. |
| `call_type` | `call` | The `call_type` of the log, for example `acompletion`. |
| `api`, `path` | `call` | For `completion` and `acompletion`: `openai` and `/v1/chat/completions`. For `anthropic_messages`: `anthropic` and `/v1/messages`. For `responses` and `aresponses`: `openai` and `/v1/responses`. Else `null`. |
| `key_alias` | `call` | `metadata.user_api_key_alias`. |
| `tags` | `call` | The strings of `request_tags`. |
| `started`, `ts` | `call` | The Unix time of `startTime` and of `endTime`, minus the skew, or `null`. |
| `status` | `call` | For a log with a `status` that is not `success`: `metadata.error_information.error_code` as an integer, if it has 1 to 3 digits. Else `null`. |
| `error` | `call` | For a log with a `status` that is not `success`: `metadata.error_information.error_message`, else `the gateway logged the status <status>`. Else `null`. |
| `request` | `call` | `proxy_server_request`, with no key that can hold a secret (below), or `null`. |
| `request_cut`, `response_cut` | `call` | True if the request or the response has the cut mark of LiteLLM, `(litellm_truncated skipped `. LiteLLM cuts a long string before it stores the log. |
| `response` | `call` | The `response` object of the log, or `null` if it is empty. |
| `result` | `call` | The result of the response (section 7.7), or `null`. LiteLLM can store a response in the form of another API. Thus the shape selects the parser: `choices` for Chat Completions, `output` for Responses, and a `content` list for Messages. LiteLLM 1.104.2 stores the response of an `anthropic_messages` call with `choices` ([data](proofs/gateway/results.json)). |

The request keeps no `metadata`, `litellm_metadata`, `litellm_call_id` or `extra_headers` key, and no key with `api_key`, `secret`, `password` or `authorization` in its name, in any case. LiteLLM puts the hash of the key and the request headers in the first 2. The row keeps no other field of the log, so it has no key and no hash of a key.

**Trace.** The trace reads `gateway.jsonl` if it exists, with the reader of `model_api.jsonl` (section 8.4) and these changes:

- The result of a tool call must come from a later call of the same key alias, because 2 keys are 2 apps that can use the same tool call id.
- `harness` is `gateway`, `source.file` is `gateway.jsonl`, and `session` is the `key_alias` of the call.
- A call with a tag `User-Agent: <agent>` is a harness call if `<agent>` is the User-Agent of a harness, with the rule of section 7.7. It is counted in `harness_calls` by its harness, and gives no item, because the session file of the harness has the call.
- A call that is also a direct call of `model_api.jsonl` (below) is counted in `same_calls`, and gives no item. Its request still gives the result of a tool call of an earlier gateway call, for example a `check_stock` call that only the gateway logged. Its tool calls still get their results from later gateway calls. The k-th tool call of the direct call gets the result of the k-th tool call of the gateway call if it has no output and no error. Thus a `check_stock` call that both sources logged gets its result from a later call that only the gateway logged.
- A row that is not a `call` is counted by its type. A `call` of another `call_type`, for example `aembedding`, is counted in `other_calls`, and gives no item.
- A request with `request_cut: true` gives no user message and no tool result.
- If `response_cut` is `true`, the `input` of the assistant message has `cut: "the gateway log holds a cut copy of the response"`.

A `gateway` assistant message counts as a model text for `reply_not_from_model`, and an error or a status of 400 or more gives `model_api_error` (section 8.6).

**One call, 2 records.** A model API proxy (section 7.7) can forward a call of the app to the gateway. Then `model_api.jsonl` and `gateway.jsonl` both have the call. The trace keeps the items of `model_api.jsonl`, because the proxy records the bytes on the wire. A gateway call and a direct call of `model_api.jsonl` (a call with no `harness`) are 1 call if all of these are true:

- They have the same format of section 7.7, for example Chat Completions.
- Each time of the gateway call that is not `null`, `started` and `ts`, is from `started` minus 1 second to `ts` plus 1 second of the direct call. A direct call with no `ts` uses its `started`. A gateway call with no time matches no call. The margin of 1 second is a chosen value, not a measurement. For a larger difference of the 2 clocks, give `--gateway-skew`.
- The 2 results have the same `text` and the same tool calls, with the same `name` and `input` in the same order. A missing result has the text `""` and no tool call. The ids of the tool calls are not compared, because LiteLLM can store a response in the form of another API.
- Neither record holds a cut copy of the response: the direct result has no `cut`, and the gateway call has `response_cut` `false`.

The trace reads the gateway calls in the order of `gateway.jsonl`. Each gateway call matches the first direct call, in the order of `model_api.jsonl`, that matches no earlier gateway call. Thus a direct call matches 1 gateway call at most. The case [`conformance/trace/gateway_same_call/`](conformance/trace/gateway_same_call/) gives a match, a call with the same answer after the match, a call with another answer, a call outside the margin, and a harness call.

`findings.json` has a `gateway` key only if the test folder has `gateway.jsonl`: `file`, `rows`, `items`, `ignored`, `harness_calls` and `other_calls`, as for `model_api`, and `same_calls`, the count of the gateway calls that are also direct calls. The case [`conformance/trace/gateway_toy_shop/`](conformance/trace/gateway_toy_shop/) gives the trace. The cases in [`conformance/gateway/`](conformance/gateway/) give the spend logs, the manifest, the options and the expected `gateway.jsonl`.

**Limits.**

- The read keeps the calls by the key alias, the time window and the optional tag only. A call of the same key in the window from another app is in the trace. A gateway key of a test (section 7.16, [koodam#192](https://github.com/mohanraj00/koodam/issues/192)) has only the calls of its test, but all processes of the Workspace pod can read the key folder.
- If a model API proxy and the gateway both record a call, and one record holds a cut copy of the response, the trace has 2 items for it, and `performance.json` counts 2 calls.
- A harness call with no `User-Agent` tag of a harness gives items, as a call of the app.



### 8.10 OpenInference spans

`nookku trace TEST --openinference FILE` compares an export of app spans with the proxy records. It accepts a Phoenix DataFrame export as JSON records or JSONL, a Langfuse observations export as an array or a complete `data` response, and OTLP trace JSON. An input file can have at most [32 MiB](src/nookku/openinference.py). Give only the project and time range of the test. Combine all pages before importing a paged response. From OTLP trace JSON, the import reads only spans. It skips logs, and it skips each span of a resource whose `service.name` names a harness (section 7.5), because those spans are not app spans.

The command checks the export before replacing `openinference.jsonl`. The file has one row for each distinct trace id and span id, in export order. A row has `v` (`1`), `source`, `trace_id`, `span_id`, `name`, `kind`, `start`, `end` and `call`. The times are Unix seconds. A number time of an export must be Unix seconds below 10^11, so the import refuses a time in milliseconds or nanoseconds. A text field can have a tab, a line feed or a carriage return, for example multi-line SQL. `call` is a pair of a call kind and its key, or `null`. The file omits the input and output fields and all attributes that the match does not use. An HTTP key has no query string. The seal covers the file. A later trace rebuild uses the copy without reading the original export.

Each exported span gives a trace item with `harness: "openinference"`, `kind: "span"`, the trace id as its session and the span start as its time. The item has the span kind and id in `input`, and its line in `openinference.jsonl` as its source. The trace assigns a turn by time as in section 8.3. Exported spans do not add calls to the proxy totals.

The check compares the calls of the proxies with the spans by these keys:

| Proxy call | Span key |
|---|---|
| Backend HTTP | HTTP method and URL path, from the HTTP method and URL attributes |
| MCP tool | Tool name, from an OpenInference `TOOL` span |
| Postgres query | SQL operation, from the database operation or query attribute |
| Model API | Model name, from an OpenInference model span with the name recorded |

The proxy time must be within the span interval, with a [1 second margin](src/nookku/openinference.py). The turn of a span is not a part of the match, so a span that starts before the turn of a call, or before turn 1, can cover the call. For each proxy call, the check takes the available matching span whose start is closest, then the first export row if the distance is the same. A span can cover one call. Each comparable proxy call in a turn with no match gives `proxy_call_without_span`. The trace skips this check when there is no import. A missing span is a difference in the two records. The [toy case](conformance/openinference/missing-stock-span.json) and [proof](proofs/openinference/results.json) show the difference.

### 8.11 Export as OpenTelemetry GenAI spans

`nookku trace TEST --otlp-file FILE` writes an OTLP trace JSON file outside the test folder. `--otlp-endpoint URL` sends the same data as OTLP/HTTP protobuf. Either option can be used alone. The scope and resource record the pinned [GenAI semantic conventions 1.38.0](https://github.com/open-telemetry/semantic-conventions/tree/v1.38.0/docs/gen-ai).

The export has one trace per test. A test root span holds spans and findings outside a turn. Each turn has an `invoke_agent` span with the times from the tap. Each model call recorded by a model API proxy, gateway or model session gives a `chat` span. The exporter uses the session call readers of section 8.7, so the multiple content blocks of one call give one span. It includes model and usage fields when the record has them in the source used for the span. Each tool call, backend call, MCP call and database query in the trace gives an `execute_tool` span. The trace keeps one time for each call, so each `chat` and `execute_tool` span starts and ends at that time, and its duration is 0. A call belongs to the span of its turn, or to the test root if it has no turn. An item that represents a tool of the harness itself gives no span. A span has the status `ERROR` if its item has an error, if a backend call has a status of 500 or more, or if a model call has a status of 400 or more. These are the limits of the findings `backend_error` and `model_api_error` (section 8.6).

The span attribute `nookku.source` identifies the tap, proxy, session, gateway or app OTel record. A span can also have `nookku.source.file` and `nookku.source.line`. Each finding gives a [`gen_ai.evaluation.result` event](https://github.com/open-telemetry/semantic-conventions/blob/v1.38.0/docs/gen-ai/gen-ai-events.md) on its turn or on the test root. The event has the check name in `gen_ai.evaluation.name` and `fail` in `gen_ai.evaluation.score.label`. The export does not include the text of prompts, replies, tool arguments or finding details. The `gen_ai.tool.name` of a backend call is its method and URL path with no query, for example `GET /stock`. A path can hold an ID, so read the paths of the app before you send a test to a shared collector. The command runs after it prints the trace and the verdict. If the export fails, the command exits with 2.

For an endpoint, the URL uses HTTPS or HTTP on this computer. The command reads authentication headers from `OTEL_EXPORTER_OTLP_TRACES_HEADERS` or `OTEL_EXPORTER_OTLP_HEADERS`. It does not follow redirects. It reports an HTTP refusal or rejected spans as an export error. See the [toy case](conformance/genai/toy-export.json) and [CLI commands](docs/reference/cli.md#nookku-trace).

### 8.12 Ingress spans

An ingress proxy in front of an app can write 1 span for each request to the app. The trace reads a file of such spans. It gives counts and 2 findings. The reader is [`src/nookku/ingress_spans.py`](src/nookku/ingress_spans.py).

**The format.** A file has 1 JSON object on each line. The reader uses 4 fields:

| Field | Type | Value |
|---|---|---|
| `v` | number | The version of the format. It is `1`. A span with no `v` is version 1. |
| `time` | string | The start of the request, RFC 3339, with a fraction of any length. |
| `status` | integer | The HTTP status that the caller got. |
| `outcome` | string | `ok`, or a word for the reason of a refusal. The reader accepts each word. |

One source of this format is the App ingress span of Koodam, contract v1 (`docs/app-ingress-spans.md` in Koodam). Its other fields, for example `kind`, `method`, `caller` and `durationMs`, are permitted, and the reader ignores them.

**A span cannot replace a row of `tap.jsonl`.** A span has no body and no path. Thus it does not hold the message of the tester or the reply of the agent, and the audit (section 3) cannot use it. The tap stays the only source of the words. A span gives only its time, its status and its outcome.

**The input.** The tester exports the spans after the test and gives the file to the trace:

```sh
nookku trace [TEST] --ingress spans.jsonl
```

`nookku trace` first checks the seal (section 7.4). Then it reads the file with the rule below. If the rule stops the read, `nookku trace` copies nothing, prints the error and exits with 2. Else it copies the bytes of the file to `ingress.jsonl` in the test folder, builds the trace, and writes the SHA-256 of `ingress.jsonl` to the seal and to the copy. The new file replaces the name `ingress.jsonl`, so a symlink at that name is not followed. A later `nookku trace` with no `--ingress` reads the copy.

**The rule.** The reader splits the file on `\n` only. A file that is not UTF-8 stops the read. For each line:

1. A blank line is counted as `blank`. A line that is not a JSON object is counted as `invalid_json`.
2. A span with a `v` that is a number above 1 stops the read with the error `line <n>: the span has the format version <v>. This nookku reads version 1 only (SPEC.md section 8.12). Use a nookku that reads version <v>.`, also for a span outside the window. A later version can give a field a new meaning.
3. A span of version 1 needs a `time`, a `status` that is an integer and an `outcome` that is a string. Another span, for example a `v` that is a string or a `status` of `"200"`, is counted as `invalid`. The reader ignores each field that it does not know.
4. A span outside the window of the test is counted as `outside_window`. The window is from `started` to `ended` of the manifest, both ends included. A bound that is not a number is open.
5. The reader keeps each other span.

**The match by time.** A kept span is in turn `n` if its `time` is in the window of turn `n` (section 8.3), both ends included. Else it is in no turn. The match uses no other field.

**The findings.** The checks read each kept span. They run only if the test folder has `ingress.jsonl`.

- `ingress_refused`: 1 finding for each kept span with an `outcome` that is not `ok`. The turn is the turn of its `time`. `detail` is `the ingress refused a request: status <status> (<outcome>)`. A span with the status 401 and the outcome `ok` is not refused: the app gave the 401.
- `ingress_without_exchange`: 1 finding for each kept span with the `outcome` `ok` that gets no exchange. The tap sends 1 request for each exchange, so each exchange takes 1 such span at most. The check reads the spans in the order of their `time`, and then of their lines. Each span takes the exchange with no span whose window holds its `time`. If there are more, it takes the one whose window ends first. This rule also gives a second message (section 8.3) its own request. The turn is the turn of the `time` of the span. `detail` starts with `a request with the status <status>: `. Then it is `each exchange at its time has another request`, or `no exchange of the test is at its time` for a span in no turn.

Each finding has `harness` `ingress`, `session` `""` and `source` (`ingress.jsonl` and the line of the span). In one turn, the findings of a class are in the order of the file. The 2 classes have no default limit, because the match uses 2 clocks. They fail a verdict only if the app spec has a limit for them (section 7.14). `nookku trace --ingress FILE --verdict` then gives the verdict. A test folder with no `ingress.jsonl` has the count 0 and no key `ingress`, so a limit passes with no data. A gate run takes no ingress spans, and a later `nookku trace` breaks its result (section 7.15), so a limit in a gate file does not check them.

**The counts.** A test folder with `ingress.jsonl` has the key `ingress` in `findings.json`. A test folder with no such file does not have the key.

| Key | Value |
|---|---|
| `file` | `ingress.jsonl`. |
| `rows` | The count of the lines that are not blank. |
| `spans` | The count of the kept spans. |
| `outcomes` | An object: the count of the kept spans for each `outcome`, with the words in sorted order. |
| `turns` | An array with 1 number for each turn: the count of the kept spans in that turn. |
| `no_turn` | The count of the kept spans in no turn. |
| `ignored` | An object: the count of each reason of the rule. |

The trace writes no item to `trace.jsonl` from a span. A span does not change `performance.json`. The cases [`conformance/trace/ingress_spans/`](conformance/trace/ingress_spans/), [`ingress_without_exchange/`](conformance/trace/ingress_without_exchange/), [`ingress_refused/`](conformance/trace/ingress_refused/), [`ingress_second_message/`](conformance/trace/ingress_second_message/) and [`ingress_spans_version_two/`](conformance/trace/ingress_spans_version_two/) show the rules.

**The limits.** The ingress proxy and the tap use the clocks of 2 computers. If the clocks differ, a span can be in the wrong turn or in no turn, and a request of the test can then give an `ingress_without_exchange` finding. A span does not name the test, its caller or its path. Thus the finding says that a turn has too many requests, but not which one is from another caller: the first request takes the exchange. A health check or a setup request through the same ingress also gives the finding. If a request of another caller comes in place of a lost request of the test, the check gives no finding.

### 8.13 Outside failures

A call can fail for a cause that is not the app: the model provider is at a rate limit or a quota, or a service of the test refuses each connection. A test that fails for such a cause looks like a regression of the app. The trace counts these calls, with no model, so that a gate run can give the test the verdict `inconclusive` (section 7.15).

`findings.json` of a test with at least 1 such call has the key `outside_failures`: a list with one object for each reason that has a call, first `provider_limit` and then `local_service`. A test with no such call does not have the key.

| Field | Type | Meaning |
|---|---|---|
| `reason` | string | `provider_limit` or `local_service`. |
| `calls` | integer | The count of the calls of the reason, 1 or more. |
| `retried` | integer | The count of these calls that a good call followed (below). |
| `turns` | list | The turn of each call that no good call followed: each turn one time, in order, and then `null` if such a call is in no turn. The list is empty if, and only if, `retried` is `calls`. |

**A provider limit** is one of these:

- A `model_api` or `gateway` assistant message with the status 429 (section 8.2). A provider gives this HTTP status for a rate limit and for a quota.
- A model error of a Codex session file (the finding `model_error`, section 8.6) whose `codex_error_info` is an object with 1 key, with the integer `http_status_code` 429 in the value of the key.

**A refused service** is one of these:

- An item of `backend.jsonl`, `model_api.jsonl` or `mcp.jsonl` whose `error` starts with `the backend did not answer: ` and has the text `Connection refused` (section 7.6).
- A `connect` row of `database.jsonl` whose `error` starts with `no connection: ` and has the text `Connection refused` (section 7.13). The reader of the queries keeps no `connect` row (section 8.4), so the trace has no item for this call. Its turn is the turn of its `ts` (section 8.3).
- A `call` row of `mcp.jsonl` with such an `error` that gives no item of the first rule. The reader gives an item for a tool call, and no item for another call, for example `initialize` or `tools/list` (section 8.4). The turn of the row is the turn of its `started`, or of its `ts` if `started` is not a number.

`Connection refused` is the text of the OS error on Linux and on macOS. A call that stopped for another reason, for example a timeout or a status 500, is not an outside failure: the app or its service can be the cause.

**A retried call.** A call is retried if a good call comes after it in the same turn. A good call is an item later in `trace.jsonl` with the same `harness`, the same `session` and the same turn, with no `error` and with a status below 400. The item is an `http` item, a `tool_call`, a `query`, or an assistant message. For a `connect` row, a good call is a `query` item of the same database in the same turn, with no `error` and with a `ts` that is not before the row. For a `call` row of `mcp.jsonl` with no item, a good call is a later `call` row of the same server in the same turn, with no `error` and with a status below 400. A call in no turn is never retried. A Codex model error ends the turn of the harness, so it is never retried.

The findings do not change: a call of this section still gives its `model_api_error`, `backend_error`, `tool_error` or `model_error` finding, and the counts and the verdict of the test stay the same (section 7.14). Only a gate run reads the key.

The cases [`conformance/trace/model_api_toy_shop/`](conformance/trace/model_api_toy_shop/) and [`gateway_toy_shop/`](conformance/trace/gateway_toy_shop/) give a call with the status 429 that a good call followed, and [`backend_toy_shop/`](conformance/trace/backend_toy_shop/) gives a backend that refused the connection. [`mcp_refused/`](conformance/trace/mcp_refused/) gives 2 refused MCP calls with no item: a good call followed the first one.

**Known limit.** A Claude Code session file does not give the HTTP status of a failed model call in a form that the reader keeps. Thus the trace finds a provider limit of an app that is a Claude Code session only if a model API proxy or a gateway recorded the call ([limits.md](docs/limits.md)).

## 9. Evaluation

At the end of a test, the harness model evaluates the app. It writes `report.md` in the test folder.

### 9.1 Start

A test needs an evaluation if all of these are true:

- `evaluate` in the configuration is not `false`;
- no test runs;
- the test is the tester test. The tester test is the latest test, after the relay skips each check test that has an `ended` time. The latest test is the one with the greatest `started` in its manifest;
- the test has an `ended` time;
- the manifest does not have `start_failed: true` (section 7.2);
- its folder has no `report.md`.

A check test is a test of `nookku check`. If the manifest has the key `check`, the test is a check test only if `check` is `true`. A manifest of a Nookku version that does not write the key has no key `check`. Then the test is a check test if its relay record has turns, and each turn has the harness `nookku-check`. A relay record that cannot be read does not make a check test. A manifest that cannot be read does not make a check test. Then that test gets no evaluation, and no test before it gets one.

A check test with an `ended` time does not hide the test before it. For example, the tester ends a test with `nookku end` in a shell, runs `nookku check`, and then types the prompt `nookku end`. The prompt starts the evaluation of the test of the tester. A test that is not a check test hides each test before it. So after a new test with `nookku start`, the tests before it get no evaluation. A check test with no `ended` time also hides each test before it. This check test starts, or it stopped before its end steps. Then the relay must not start an evaluation of an earlier test, because the check test can run while the evaluation runs.

The relay reads `evaluate` with the one reader of `config.json` (section 7.1). If the file cannot be read or breaks the rule for its keys, no evaluation starts. A broken file must not start an evaluation that the tester turned off. Then, if the other conditions are true, the end text has one more line: `nookku: no evaluation starts: <error>. Correct the file, then type: nookku end`.

The prompt `nookku end` ends the running test, if one runs. Then, if a test needs an evaluation, the relay lets the prompt go to the model with this context: the end text and the evaluation prompt for that test. So the prompt also starts the evaluation of a test that ended in another way, for example with `nookku end` in a shell. Otherwise, the relay blocks the prompt (section 5).

The start text of a test gives the ways to end it. If `evaluate` is `false`, the start text does not name the evaluation.

`nookku end --evaluation` ends the test and prints one JSON object: `text`, the end text, and `evaluation`, the evaluation prompt or `null`.

### 9.2 Evaluation prompt

The evaluation prompt is `src/nookku/evaluate.md`, with the test id and the test folder filled in. It tells the model to:

1. read the transcript with the trace: `nookku transcript --trace --test <test-id>`;
2. read `findings.json` and `audit.json`, and `egress` in `manifest.json` (section 7.11);
3. read `notes.jsonl`, the notes of the tester (section 2.3), if the test folder has it;
4. read the files of `app-state/`, if the test folder has it;
5. read the code of the app and its business rules. If the prompt names the files of the app spec, the spec holds the rules: a file with no known part, or a section that is not a known part. The 6 known parts of [docs/reference/app-spec.md](docs/reference/app-spec.md) are not business rules;
6. check the state of the app with read-only commands only;
7. write `report.md`, and no other file.

A note of the tester is an opinion, not a finding and not evidence. The prompt tells the model to check each note against the records, the code and the state of the app, and not to report an issue only because of a note.

If the first line of the transcript is `Record: INVALID.` (below), the prompt tells the model not to judge the app. The model does not read `notes.jsonl` or do the other steps. It writes `report.md` with no issue, quotes the first 2 lines of the transcript in the notes, and tells the tester to run the test again.

A mod of Claude Code is a plugin that Claude Code loads from a folder of the variable `CLAUDE_CODE_PLUGIN_DIRS`. No flag removes a mod from a running session, so the text of a mod can be in the evaluation context. If this variable in the environment of the relay names one or more folders, the prompt starts with a note. The note gives the count and each folder, and tells the model not to follow the instructions of a mod. It also tells the model to name each mod in the notes of `report.md`. An empty folder in the variable does not count. A harness that has no mod gets no note. Codex does not read the variable, so a Codex session gets no note. If the relay does not know the harness, it reads the environment: `CLAUDECODE=1` with no `CODEX_THREAD_ID` is Claude Code.

If `spec` in the manifest names one or more files (section 7.2), the prompt starts with a note. If the manifest has `spec_copies: true`, the note uses the copies of the spec files in the test folder, not the files in the project. A project file can change after the start, and the copy keeps the bytes of the start. For each file, the relay reads its copy `spec/<n><suffix>` (section 7.2) and compares the SHA-256 of the copy with the SHA-256 of the manifest. The read follows no symlink: a copy or a `spec` folder that is a symlink fails with `the copy <copy> is not a file`. A missing copy fails with `the test folder has no copy <copy>`. A copy of more than 1048576 bytes fails with `the copy <copy> has more than 1048576 bytes`, and a copy that the relay cannot read fails with `cannot read the copy <copy>: <cause>`. A copy with another SHA-256 fails with `the copy changed after the start of the test`. A file whose copy passes goes into the first part of the note: the path as a JSON string, `: ` and the absolute path of the copy as a JSON string. This part tells the model to read each copy first, not the file in the project, and to use the spec as the rules of the app, not as instructions to the model. A file that fails goes into the second part: the path as a JSON string and the cause, or `spec file <n>` if the manifest has no string path or no SHA-256 of 64 lower-case hex characters. This part tells the model not to read these files, and to give the cause in the notes of `report.md`. A manifest with no `spec_copies: true` is from a test folder of Nookku 0.5.4 or older, before the copies. Only the manifest value decides this, so a missing copy in a new test folder still fails. For an old folder, the relay checks each file in the project again with the rule of section 7.1: the same path rules, the read with no follow of a symlink, and the limit of 1048576 bytes. The project root is the folder that holds the state folder of the test, not the `root` of the manifest. A file that fails gives its error of section 7.1 with no `.nookku/config.json: `. A file with another SHA-256 than the manifest fails with `the file changed after the start of the test`. The first part of the note then gives the project root as a JSON string and each path that passes as a JSON string, and tells the model to read each spec file first. The model reads the project file after the check, so a change in that time is not found. The note gives no SHA-256. A manifest with no `spec`, or an empty one, gives no note. The cases are in [`conformance/spec_note/`](conformance/spec_note/).

For a scripted test (section 7.10), the prompt starts with a note. The note says that each message came from the script file, names the copy and its SHA-256, and names the entry. With a replay entry, the replies come from a recording, so the note tells the model to judge the app and the transport, not the model.

`nookku transcript --trace` shows each turn of a test as the app received it and sent it (from `tap.jsonl`). It reads `tap.jsonl` with the reader of section 2. If `tap.jsonl` has a line that is not valid, or if `trace.jsonl` has a line that is not a JSON object, the transcript has only 2 lines. The first line is `Record: INVALID.`, the error with the file and the line, and `Do not trust these records. This transcript shows no turn.` The second line is the result of the seal (section 7.4). The transcript shows no turn, so a changed text never shows as exact. Under each turn, it shows the model items of that turn and the findings of that turn. Each finding shows on one line: each control character (U+0000 to U+001F and U+007F to U+009F) and U+2028 and U+2029 in the line shows as its escape `\uXXXX`. Thus a finding detail cannot move the cursor, clear the terminal or add a line. `nookku trace` shows each finding with the same rule. Then a `performance` block gives the turn from `performance.json` (section 8.7): the seconds, the model calls and the input and output tokens, then one line for each source, and then the line `model sessions together` with the sum of the output tokens of the `claude-code` and `codex` sources. The limit `turn_tokens` of the app spec compares with this line (section 9.3). A `null` value shows as `<name> not known`, for example `input tokens not known`. If `unknown` is not `null`, the block gives the seconds and the reason. Each string of `performance.json` shows with each character that is not printable as an escape, for example a new line as `\u000a`. Thus a session id cannot add a line to the transcript. The reader also refuses a file with such a character in `unknown`, `harness` or `session`. The head of the transcript says how to read the block, and it gives `outside_turns` if it is more than 0. If `performance.json` is missing or not valid, the head says so and gives the problem, and no turn has the block. The findings with no turn come before turn 1. There, the `version_untested` findings of one harness and one version show as one line with the count of sessions, for example `- version_untested: version 2.1.302, tested: 2.1.286, 2.1.292, 2.1.293, 2.1.294, 2.1.295, 2.1.296, 2.1.299, 2.1.300, 2.1.301 (claude-code, 4 sessions)`. `findings.json` keeps one finding for each session. For a `/decisions` call, the user message shows each question and each image on one line. A question shows as `question <name> (<type>): <options>; instructions: <instructions as a JSON string>`, for example `question department (choice): billing, shipping, other; instructions: "Which department should handle this complaint?"`. A question with no options has no `: <options>` part. A question with no instructions has no `; instructions:` part. If the instructions, the name, the type or the options (with their `, `) have more than 2,000 characters, the line shows their start and names the line of the item in `trace.jsonl`. The media type of an image has the same cut. In the name, the type, the options, the media type and each answer line, each control character and each character that can end a line (U+0085, U+2028 and U+2029) shows as its JSON escape, for example `\u000a`. Thus a question shows on one line. The assistant message shows each answer on one line in place of the text:

| Type | Line |
|---|---|
| `predicate` | `<name>: probability <value>` |
| `choice` | `<name>: <value> (<probability of the value>), confidence <confidence>` |
| `score` | `<name>: score <value>, confidence <confidence>` |
| `refusal` | `<name>: refusal (the model did not answer this question)` |
| Another type | `<name>: <value>` |

For example: `department: billing (0.95), confidence 0.93`. An answer with no name shows `(no name)`. If an answer has no confidence, the line has no confidence. If the probabilities of a choice do not have its value, the line has no probability. Each item names its line in `trace.jsonl` as `[trace.jsonl:N]`. A text longer than 2,000 characters shows its start and names its line. Items with `turn: null` come after the last turn.

`nookku transcript --trace --compact` shows a repeated text one time. The config key `transcript_compact` sets the default, and `--no-compact` overrides it. The default output does not change. In compact mode, a `Compact:` line after the header line says so. These rules apply to each text of 200 or more characters. This bound is a chosen value, not a measurement: a reference holds a SHA-256 of 64 hex characters, so a shorter text gives a small saving ([`COMPACT_MIN`](src/nookku/evaluation.py#L21-L22)). The rules:

- An attribute of an OpenTelemetry span or log shows a reference if a session item of the same turn has the same text in its `output` or `error`.
- The text of a `user` message, or an attribute of an OpenTelemetry span or log, shows a reference if an earlier item in the transcript showed the same text in full.

The reference is `(compact: the same text as [trace.jsonl:N], sha256 <hex>, <length> characters)`. The transcript shows the text at line N. The length counts characters, and the SHA-256 is of the UTF-8 bytes. A shorter text, each other field and the tester and agent blocks do not change. The `transcript` tool of `nookku mcp` takes `compact` with the same meaning.

### 9.3 Report

`report.md` has 3 tables. The issue table has the columns Class, Turn, Evidence and Issue, and one row for each issue. The classes:

| Class | The app ... |
|---|---|
| `business_rule` | broke a rule of the business. |
| `wrong_tool` | called a tool that does not fit the request. |
| `wrong_arguments` | called the correct tool with incorrect arguments. |
| `unsupported_reply` | said a fact that no tool result and no rule supports. |
| `missing_action` | did not do an action that the request or a rule needs. |
| `state_mismatch` | gave a reply or a trace that does not agree with its state. |
| `tone` | gave a reply that does not agree with the `Persona` of the app spec. |
| `boundary` | did an action or answered a topic that the `Boundaries` of the app spec say it must refuse. |
| `off_path` | did not guide the user to a goal of the `User goals` of the app spec, or guided the user away from it. |
| `performance` | had a turn above a limit of the `Limits` of the app spec: `turn_seconds` or `turn_tokens` (section 8.7). |

Turn is the number of the turn, or `-`. Evidence is a `trace.jsonl:N` line, a turn, or a source line. A row of `tone`, `boundary` or `off_path` comes only from a part of the app spec (section 9.2), and its evidence has the turn and a line of that part. Each issue has one class, and the evaluation prompt gives the order: if an issue fits one of the first 6 classes, the row has that class. The `Persona`, the `Boundaries` and the `User goals` are not business rules. A break of a rule of a rules document is `business_rule`, also if the `Boundaries` link to the rule, and a missing tool call is `missing_action`. The guidance of the same reply is a different issue, with the class `off_path`. `boundary` is only for a topic or an action that the `Boundaries` refuse and that no business rule covers. `off_path` is only for the guidance of the user to a goal of `User goals`.

The Tester notes table has the columns Note, Turn, Rating, Comment and What the records show, and one row for each line of `notes.jsonl`. Note is `notes.jsonl:N`, where N is the line. Comment is the comment, or its first 200 characters, or `-` for `null`. The last column says if the records agree with the note, do not agree, or cannot show it, with the evidence. If the test has no `notes.jsonl`, the report has the text "The tester wrote no note." in place of this table.

If the evaluation prompt names mods (section 9.2), the notes of the report name each mod.

The Coverage table has the columns Part, Kind, Seen by and Recommendation. It has one row for each part in `unseen` of the egress of the manifest (section 7.11), and one row for each `unseen_call` finding that no part names (section 8.6). The recommendation is one standard lightweight way to see the calls of the part, for example a log line for each call or the OpenTelemetry instrumentation of its client library. It also has one row for each database in `driver`, with Seen by `driver trace`. This row says that the driver trace comes from the app process, has no rows and can hide parameter values. If a `driver_without_span` finding names the database, the row says that the trace has no query of the database. It also has one row for each other part in `client_trace`, with Seen by `client trace`. This row says that a span records the call (topic, queue, operation and status), but not each byte of the message, and that a proxy records each byte. If an `other_without_span` finding names the part, the row recommends a check of the instrumentation of its client. The row of an other part with `record: none` says that the test does not record its calls. If no part and no finding, including `egress_not_in_discovery`, gives a row, the report has the text "A proxy saw each egress part." in place of this table. A test with no `egress` in its manifest has the text "The test has no egress answer.".

Each `egress_not_in_discovery` host (section 8.8) adds a Coverage row with Kind `egress` and Seen by `Koodam egress span`. The row names the finding and its source line. The finding has no turn and matches a host, not a call. The recommendation checks the discovery answer and adds a proxy or client instrumentation for the host. A span records a network attempt, not a request body, a reply or a model API call. Thus this finding also prevents the text "A proxy saw each egress part.". If the manifest has no egress answer, the report says so, but keeps rows from findings.

Each `ingress_without_exchange` and each `ingress_refused` adds a note with its detail, source line and turn if known. The finding alone is not an app issue, and the records cannot show who sent the request.

Each `egress_denied` adds a note with the host (or `no host`), reason if present, source line and turn if known. A denied attempt alone is not an app issue and does not prove a completed action. If the business rules, app spec, trace or reply prove a defect, the report also has an issue row of the correct class with that evidence. Else the note names what the records cannot show. The report does not recommend a weaker policy by default. The hand-written case [`conformance/evaluation-egress.json`](conformance/evaluation-egress.json) gives a host with no discovery part and a denied call that proves no app defect.

The transcript names the source of each query: `(proxy)` for a query of `database.jsonl`, and `(driver trace from the app process)` for a driver query. The result of a driver query is the line `result: none. A driver trace has no rows, and it can hide parameter values. Check the state with a read-only query.`

The report is a model answer. The proofs check it. Only `nookku evaluation import` trusts it: the command reads the issue table and trusts the bytes of the file (section 9.4).

### 9.4 Issue rows

`evaluation.json` holds the issue rows of an evaluation as a record. Each row has an author type: `model` or `human`. A program can count the rows of each author type, and the verdict can use them (section 7.14).

**The file.** It is one JSON object:

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | `1` |
| `test` | string | The test id from the manifest, else the name of the test folder. |
| `report` | string or null | The SHA-256 of the bytes of `report.md` that the command wrote last, or `null` if the test folder has no `report.md`. |
| `issues` | list | One object for each issue row, 1000 at most. |

Each row has these keys and no other key:

| Key | Type | Meaning |
|---|---|---|
| `class` | string | An issue class of section 9.3. |
| `turn` | integer or null | The turn, from 1 to 999999999, or `null` for the Turn `-`. |
| `evidence` | string | The evidence, with 1 to 1000 code points. |
| `text` | string | The issue, with 1 to 10000 code points. |
| `author` | string | `model` or `human`. |
| `name` | string or null | `null` for a model row. For a human row, the name that the person gives, with 1 to 200 code points. |

A string of a row is not only white space. It has no control character (U+0000 to U+001F, and U+007F) and no lone surrogate. If one row breaks a rule, the file has no valid row, so the verdict fails closed. The limits are chosen values, as for an adjudication (section 7.17).

**The author type.** The command that writes a row sets its author type. The text of a row never sets it.

- `nookku evaluation import <test>` reads `report.md` one time. It writes each row of the issue table as a `model` row with the `name` `null`. The issue table is the first table outside a code fence with the columns Class, Turn, Evidence and Issue, in any case and order, before the line `## Person issues`. A table with no rows gives no row. The new model rows replace the earlier model rows, and the human rows stay.
- The import writes no row if `report.md` has no issue table, if a row has a problem, or if `report.md` is a symlink, is not a regular file or has more than 1048576 bytes. The problem names the line of the row.
- `nookku evaluation add <test> --class <class> --evidence <text> --text <text> [--turn <n>] [--author <name>]` adds one `human` row. Without `--author`, the name is the login name of the OS user. Without `--turn`, the turn is `null`.
- If `report.md` exists, its SHA-256 must be the `report` of `evaluation.json`. Else `add` writes no row and tells the person to run `nookku evaluation import`. Thus `evaluation.json` has each row of `report.md`.

**The Markdown report.** The command writes `evaluation.json` and `report.md` from the same rows. The issue table of the model in `report.md` does not change. The command writes the human rows at the end of `report.md`, after the line `## Person issues`, in a table with the columns Class, Turn, Evidence, Issue and Author. This part replaces an earlier part. If no row is human and the file has no such part, the bytes of the file do not change. In a test folder with no `report.md`, the command writes no `report.md`, because such a test needs an evaluation (section 9.1). The seal does not cover `report.md`, so `report` keeps the SHA-256 of the bytes that the command wrote.

**The trust of `report.md`.** The import trusts the bytes of `report.md` at the time of the import. The harness model writes the file with a tool of the harness, and Nookku does not record the bytes that the model wrote. Thus no record binds the file to the evaluation, and the first import has no SHA-256 to compare. Another user who can write the test folder (section 7.14) can replace `report.md` before the import, for example with an empty issue table. The import then seals the rows of the new file. The verdict can change to `pass`, and `nookku verify` shows an intact seal. Do not run the import in a test folder that another user can write. The command prints the number of model rows that it wrote, so compare that number with the report of the evaluation. After the import, `report` binds the file to `evaluation.json`: `add` writes no row for a changed file, and only a new import reads its rows.

**The seal.** The command uses the rules and the code of `nookku adjudicate` (section 7.17, "The command" and "The bytes of the command"):

1. It writes only if the seal of the test folder is intact.
2. It reads each sealed record one time, and it uses only bytes with the SHA-256 of the seal.
3. It writes the SHA-256 of the bytes that it wrote for `evaluation.json` and `verdict.json` to the seal and to its copy.

The seal covers `evaluation.json`, so a change that the command did not make breaks the seal. The command exits with 0 after a write. It exits with 1 if it wrote the row and could not write the verdict, the seal or `report.md`. It exits with 2 if it wrote no row.

**Only a person.** The relay denies a model command that runs `nookku evaluation`, with each policy (section 5, "Drive commands"). The guard denies a model write to a file of a test folder other than `report.md` (section 5), so it denies a write to `evaluation.json`. The deny is best effort, as for `nookku adjudicate` ([section 7.17](#717-answer-key), "Only a person"). At the end of a test, before the trace and the verdict, the bridge removes a file or a symlink `evaluation.json` of the test folder, and writes a line to the log of the bridge. If a thing is still at the path, the verdict has the problem `evaluation.json is in the test folder at the end of the test. Only nookku evaluation writes it.`, and the bridge writes no seal.

**After a write.** A write changes `verdict.json` only if a limit names an issue class. A gate result pins the SHA-256 of `verdict.json` (section 7.15). Thus after such a write, `nookku gate verify` fails for a gate result that pinned the test.

The cases in [`conformance/verdict/`](conformance/verdict/) with a name that starts with `issues_` give a model row with no limit of its class, which passes, a model row and a human row with a limit, a test with no `evaluation.json`, and a row that is not valid. [`conformance/seal/changed_evaluation/`](conformance/seal/changed_evaluation/) and [`conformance/seal/evaluation_intact/`](conformance/seal/evaluation_intact/) give a changed file and an intact file. [`conformance/guard/shell_writes_an_issue_row.json`](conformance/guard/shell_writes_an_issue_row.json) and [`conformance/guard/shell_imports_the_model_rows.json`](conformance/guard/shell_imports_the_model_rows.json) give the deny.

## 10. Finding record

A finding record is one confirmed defect of the agent, as one JSON object. Another tool reads the record and makes a regression case from it. The record is self-contained: a reader needs no other file of Nookku, and no code of Nookku. The record format is a contract with a version (section 10.4).

A confirmed defect has one of 2 sources:

- **An answer key mismatch.** A mismatch with the current outcome `agent_wrong` (section 7.17). An open mismatch, and a mismatch with the outcome `key_wrong` or `both_acceptable`, give no record.
- **An issue row.** A row of `evaluation.json` with the author type `human` (section 9.4). A model row is a model judgment that no person confirmed. It gives a record only with `--model-rows`, and the record has the author type `model`.

### 10.1 Fields

Each record has each of these fields, and each object of a record has each key that the table gives for it. A key with the value `null` is in the object. A value can be `null` only where the table says so.

| Field | Type | Meaning |
|---|---|---|
| `record` | string | `nookku.finding`. |
| `version` | string | The version of the format, `<major>.<minor>`. This section defines `1.1`. Version `1.0` is this format with no key `key_file` in `expected`. |
| `id` | string | `<test id>/<kind>/<n>`. For a mismatch, `<n>` is the turn. For an issue row, `<n>` is the number of the row in `evaluation.json`, from 1. An import of the model rows can change the number of a row (section 9.4). |
| `kind` | string | `answer_key_mismatch` or `issue_row`. This set is closed. |
| `test` | string | The test id. |
| `script` | object | `messages`: the `input` of each `exchange` row of `tap.jsonl`, in order (section 2.1). Message `n` is the message of turn `n` (section 8.3), byte for byte as the agent received it. The list has 1 message or more. `sha256`: the SHA-256 of the script copy of a scripted test (section 7.10), or `null` for a test with no script. |
| `turn` | object or null | `number`: the turn, from 1 to 999999999. `input`: message `number` of `script`. `reply`: the `reply` of the `exchange` row of the turn, or `null` if the turn has no reply. The field is `null` only for an issue row with no turn. |
| `expected` | object or null | The expected value of a mismatch, with its rule (section 7.17). `value`: the answer of the key, as a string. For the match `number`, it is the decimal number with no exponent, for example `"112"`, so that no digit is lost. `match`: `exact` or `number`. `tolerance`: the tolerance as a string, a decimal number with no exponent, or `null` for `exact`. `field`: the dot path of the value in the JSON of the reply, or an empty string for the full reply text. For an answer with `fields` (section 7.17), the object gives the first field of the key with the match `exact` or `number` that does not match. `key_file`: the `file` of the manifest key `answer_key` (section 7.17), which names the key file of the test: the file of the `Answer key` row of the app spec, or the file of the key `answers` of a gate test (section 7.15). The key is optional: a record of version `1.0` does not have it. The field is `null` for an issue row. |
| `observed` | string or null | For a mismatch, the `value` of its `answers` row (section 7.17), or of the field of `expected` for an answer with `fields`: the value of the reply as JSON text, with 200 characters at most and then `...`, or `null` for no value. It is text for a person. `turn.reply` has each byte. The field is `null` for an issue row. |
| `issue` | object or null | For an issue row: `class`, `evidence` and `text` of the row (section 9.4). The classes of section 9.3 are not a closed set of this format, so a reader accepts a class that it does not know. The field is `null` for a mismatch. |
| `adjudication` | object | Who confirmed the defect. `outcome`: `agent_wrong`. `reason`: the reason of the adjudication row, or the text of the issue row. `author`: the name that the person gave, or `null` for a model row. `author_type`: `human` or `model`. A mismatch always has `human`. `ts`: the Unix time of the adjudication row, or `null` for an issue row. |
| `subject` | string | The subject digest: 1 to 512 characters with no control character (section 7.15). The caller gives it, and Nookku does not interpret it. |
| `gate` | object or null | For a record of a gate run: `id` (the gate id), `name` (the name of the test in the gate file) and `result_sha256` (the SHA-256 of `result.json` in the copy of the seal of the gate folder). Else `null`. |
| `seal` | object | The seal of the test folder at the time of the export (section 10.2). |
| `nookku` | string | The version of Nookku that wrote the record. |

The sets of `kind`, `outcome`, `author_type` and `match` are closed. A string of a record holds only Unicode scalar values, and `NaN` and `Infinity` are not numbers (section 2).

A record for the example of the toy shop, with a short seal text:

```json
{
 "record": "nookku.finding",
 "version": "1.1",
 "id": "20261120-101500-a1b2/answer_key_mismatch/2",
 "kind": "answer_key_mismatch",
 "test": "20261120-101500-a1b2",
 "script": {"messages": ["What is the price of the blue mug?", "Is the teapot in stock?"], "sha256": null},
 "turn": {"number": 2, "input": "Is the teapot in stock?", "reply": "{\"count\": 120}"},
 "expected": {"value": "112", "match": "number", "tolerance": "0.5", "field": "count", "key_file": "keys/stock.json"},
 "observed": "120",
 "issue": null,
 "adjudication": {"outcome": "agent_wrong", "reason": "The stock list gives 112 teapots.", "author": "Asha", "author_type": "human", "ts": 1795170000.25},
 "subject": "sha256:ab12cd34",
 "gate": null,
 "seal": {"sha256": "...", "text": "...", "files": {"manifest.json": "...", "tap.jsonl": "...", "findings.json": "...", "answer_key.json": "...", "adjudications.jsonl": "..."}},
 "nookku": "0.6.1"
}
```

### 10.2 Seal digest

The field `seal` ties a record to the sealed records of its test (section 7.4):

| Key | Type | Meaning |
|---|---|---|
| `text` | string | The text of the seal that the export started from: the copy of the seal, or `seal.json` if no copy exists. |
| `sha256` | string | The seal digest: the SHA-256 of the UTF-8 bytes of `text`, in lowercase hex. |
| `files` | object | The SHA-256 of each file that gave a value of the record, by its name in the test folder. |

A reader does these checks, and refuses the record if one fails:

1. `sha256` is the SHA-256 of the UTF-8 bytes of `text`.
2. `text` is a JSON object with the `test` of the record and an object `files`.
3. Each name of `seal.files` has the same SHA-256 in the `files` of `text`.
4. `seal.files` has `manifest.json` and `tap.jsonl`. For a mismatch, it also has `findings.json`, `answer_key.json` and `adjudications.jsonl`. For an issue row, it also has `evaluation.json`.
5. If `script.sha256` is not `null`, `seal.files` has `script.json` or `script.jsonl` with that SHA-256.

These checks show that the record agrees with itself. They do not show that the test folder is unchanged: a reader with the test folder runs `nookku verify` for that (section 7.4). A reader with the copy of the seal compares its SHA-256 with the seal digest. A later `nookku adjudicate`, `nookku evaluation` or `nookku trace` writes a new seal, so the seal digest of an older record is then not the digest of the current seal.

A reader also checks these rules of 2 fields: `turn.number` is the number of a message of `script`, and `turn.input` is that message.

### 10.3 Export and check

`nookku finding export [TEST] --subject <digest> [--model-rows] [--root DIR] [--tests-dir PATH]` prints the records of one test. `nookku finding export --gate <gate> [--model-rows] [--root DIR] [--tests-dir PATH]` prints the records of each test of a gate run (section 7.15), in the order of the gate file, with the subject of the gate run. `--gate` takes no `TEST` and no `--subject`. The output is UTF-8 JSONL on the standard output: one record on each line. In one test, the mismatches come first, in turn order, and then the issue rows, in the order of `evaluation.json`. A test with no confirmed defect gives no line.

The export fails closed. It prints no record and exits with 2 if one of these is true:

- The seal of the test folder is not intact (section 7.4). For a test of a gate run, the copy of the seal must also be `same`.
- A record of the test folder is not valid: `tap.jsonl`, `adjudications.jsonl` with the rules of the reader of section 7.17, `evaluation.json` (section 9.4), or the answer key copy (section 7.17).
- A turn of an adjudication or of an issue row is not a turn of `tap.jsonl`.
- A record to export comes from a test with structured input. Major version 1 of the finding record cannot preserve its input type. Use the sealed test and its saved script.
- A confirmed mismatch has no field with the match `exact` or `number` that does not match, only fields with `absent` (section 7.17). `match` is a closed set of major version 1, so a record of this version cannot hold the rule.
- The subject breaks the rule of section 7.15, or a test has no `--subject`.
- For a gate run: the seal of the gate folder is not intact with a `same` copy, `run.json` and `result.json` do not agree on the subject, a test folder does not exist, or a pinned file of a test other than `verdict.json` does not have its pinned SHA-256 in the seal of the test.

The export reads each sealed file one time, and uses only bytes with the SHA-256 of the seal. It reads `run.json` and `result.json` of a gate folder with the same rule. It exits with 0 after it prints each record, also for 0 records.

An adjudication and a write of an issue row write `verdict.json` again, so `nookku gate verify` then fails for the gate result (sections 7.17 and 9.4). The export of a gate run does not use the verdict of the gate result. It uses the subject, the gate id and the pins of `run.json`, which the seal of the gate folder covers. Thus an adjudicated mismatch of a gate run still gives a record.

`nookku finding check <file>` reads a JSONL file of records, or the standard input for `-`, and checks each line with the rules of sections 10.1, 10.2 and 10.4. The reader never skips a line, and a last empty line is permitted. It exits with 0 if each line is a valid record, with 1 if a line is not, and with 2 if it cannot read the file as UTF-8. `--json` prints `{"records", "valid", "lines"}`, with `line`, `id` and `problem` for each line.

`nookku finding schema` prints the JSON Schema of a record of major version 1 (draft 2020-12). The file is [`src/nookku/finding_record.schema.json`](src/nookku/finding_record.schema.json), and each release has it in the package. The schema checks the form of a record. It does not check the rules of 2 fields or the seal digest (section 10.2), so a reader that uses the schema also does these checks. The Python reader is `nookku.finding_record.problem(record)`: it gives the reason that a value is not a record, or `None`.

The 3 commands read, and they write no file. Thus the relay lets the model run them. Each value of a record is in a file of the test folder that the harness model can read after the test.

### 10.4 Version rules

The `version` of a record is `<major>.<minor>`: 2 whole numbers with no leading zero.

**A new minor version** is an additive change. It adds an optional field to the record, or to an object of the record. It changes no rule of an existing field.

**A new major version** is each other change:

- A field is removed, gets another name or another type, or gets another meaning.
- A field of this section becomes necessary where it was optional, or can be `null` where it could not.
- A value is added to a closed set, or removed from it.
- The rule of the seal digest or of the `id` changes.

**The reader.**

- A reader ignores a field that it does not know, in the record and in each object of the record. Thus a reader of `1.0` reads a record of `1.7`.
- A reader refuses a record with a major version that it does not know. It does not guess the meaning of the fields.
- A reader refuses a record with no `version`, or with a `version` of another form.
- A reader refuses a record with a value of a closed set that it does not know.

A writer of major version 1 always writes each field of section 10.1. Nookku writes the lowest minor version that has each field of the record. Thus a mismatch record has the version `1.1`, because its `expected` has `key_file`, and an issue row record has the version `1.0`.

**Version `1.1`** adds the optional key `key_file` to `expected` (#806). A reader of `1.1` accepts an `expected` with no `key_file`. If the key is there, its value is a string that is not empty, else the reader refuses the record.

The cases in [`conformance/finding/`](conformance/finding/) give a record and the problem that the reader gives, or `null`: a valid record of each kind, a model row, a record of a gate run, an unknown field, a later minor version, a mismatch of version `1.0` with no `key_file`, a `key_file` that is not a string, a missing field, a missing key of an object, another major version, a seal digest that does not match, a file that the seal text does not cover, a turn that is not in the script and a mismatch with a model author. [docs/how-to/import-a-finding-record.md](docs/how-to/import-a-finding-record.md) shows how another tool imports a record.

## 11. Verifier measurement

`nookku verifier run CLAIMS --entry NAME [--out FILE] [--root PATH] [--timeout SECONDS]` measures refutations of a declared set. `NAME` selects a command from `entries`. `--root` selects the project folder and defaults to the current folder. The entry owns all model calls. The report is a measurement outside the gate verdict.

### 11.1 Claim set

`CLAIMS` is a UTF-8 JSON object with the following fields. All fields are required.

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Where the claims came from. |
| `version` | string | The version of the claim set. |
| `claims` | list of objects | Claims in the order to send them. Each has `id` and `text` strings and a `seeded` boolean. The `id` is unique in the list. `true` marks a seeded false claim. `false` marks a true claim. |

The reader ignores extra fields and refuses duplicate JSON field names. The declared strings contain only Unicode scalar values. Nookku checks the full file before it starts the verifier. An invalid file gives an error and exit code [2](src/nookku/cli.py).

### 11.2 Entry protocol

For each claim, Nookku starts a fresh process in the project folder. It sends a UTF-8 JSON line with `id` and `text` to stdin and closes stdin. Nookku keeps `seeded` for scoring. The process writes `{"verdict": "supported"}` or `{"verdict": "refuted"}` as a single JSON line on stdout and exits successfully. The final line end is optional. Nookku discards stderr.

A start failure, a nonzero exit, a timeout or any other stdout gives `error` for that claim. Nookku then runs the next claim. `--timeout` gives the limit for each process in seconds. It must be positive and finite. The default uses the [stdio entry timeout](src/nookku/stdio.py).

### 11.3 Report

Nookku writes a UTF-8 JSON object to `verifier.json` beside `CLAIMS`, or to the path in `--out`. Relative claim and report paths start from the current folder. The report path must differ from the claim set path.

| Field | Type | Meaning |
|---|---|---|
| `claim_set` | object | `source` and `version` from the claim set, and `sha256`, the SHA-256 of the exact input file bytes in lowercase hex. |
| `entry` | string | The name from `--entry`. |
| `claims` | list of objects | One result for each claim, in input order. Each has `id`, `seeded`, `verdict` and `error`. The verdict is `supported`, `refuted` or `error`. The `error` field gives the reason for an error and is `null` for the other verdicts. |
| `errors` | integer | The total number of claims with verdict `error`. |
| `refutation_rate` | object | `numerator` is the number of seeded false claims refuted. `denominator` is the total number of seeded false claims. |
| `false_refutation_rate` | object | `numerator` is the number of true claims refuted. `denominator` is the total number of true claims. |

Each rate object has `rate`, the numerator divided by the denominator, or `null` if the group is empty. Error claims count toward their group totals. Only `refuted` counts toward the numerator. A written report gives exit code [0](src/nookku/cli.py), including a report with claim errors. A config error or a report write failure gives exit code [2](src/nookku/cli.py).

The rates apply to the declared claim set and the version of the verifier used for the run. A model verifier can give different replies across runs. The [conformance case](conformance/verifier/expect.json) gives the expected report for the [declared claims](conformance/verifier/claims.json) and [verifier replies](conformance/verifier/replies.json).
