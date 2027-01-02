# Toy shop in a browser page

The loop of this toy shop agent runs in a browser page. For each message, the page asks a stock service, asks a toy model API and replies. It uses no package and no real model. It is the example of [the guide for a browser app or a device app](../../docs/how-to/test-a-browser-or-device-app.md).

- [page.html](page.html) and [app.js](app.js) are the app. Outside a test, the page has a field for a question and uses its built-in addresses. In a test, it uses only the URLs that the entry gives, and it stops if one is missing.
- [entry.py](entry.py) speaks the agent contract ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)). It serves the page, carries the messages over a WebSocket, sends the calls of the page to the proxies of the test, and sends the spans of the page to the receiver. It accepts only a request with the random token of its run.
- [services.py](services.py) runs the stock service and the model API on port 9021.
- [config.json](config.json) has 2 entries. The default entry waits for a page that you open with the file `open-page.html`, which the entry writes at its start. The entry `browser` starts `google-chrome` with no window.
- [egress.json](egress.json) is the egress answer, and [script.jsonl](script.jsonl) has 3 messages.

[scripts/proof_browser_app.py](../../scripts/proof_browser_app.py) runs the example in a real browser ([results](../../proofs/browser-app/results.json)). [tests/test_example_browser.py](../../tests/test_example_browser.py) checks the entry with no browser.
