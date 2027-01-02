# Test a browser app or a device app

Release: nookku 1.4.0. The example is not in a release yet, and it needs no change of Nookku.

Some apps run their loop in a browser page, in a simulator or on a phone. The [bridge](../reference/glossary.md#bridge) starts each proxy of a test on `127.0.0.1` at a free port, and gives each URL to the [entry](../reference/glossary.md#entry) in an environment variable. An app on another host does not read these variables. It then calls its live services, and the proxies record nothing. This guide gives the URLs of the test to such an app.

The example is the toy shop of [examples/toy-shop-browser/](../../examples/toy-shop-browser/README.md). Its loop runs in a page: it asks a stock service, asks a model API and replies.

| Host | State |
|---|---|
| Browser page | Tested with a headless Chromium browser on Linux ([results](../../proofs/browser-app/results.json)). |
| Android emulator | Not tested. The steps below come from the Android documents. |
| Android phone, iOS simulator, iPhone | Not tested. [ADR 0004](../contributing/adr/0004-in-process-agent.md#question-4-how-does-an-app-on-another-host-connect) gives the connection that I expect. |

## How the parts connect

The entry stays on the computer of the test. It is the only part that the app connects to, so the app needs 1 address and 1 port:

```text
Nookku  --stdin, stdout-->  entry  --WebSocket-->  app
                              ^                     |
                              '---- its calls ------'
                              |
                              '--> the proxies of the test --> the services
```

1. The entry starts a local server on `127.0.0.1` at a fixed port. The app opens a WebSocket to it.
2. Before the entry reads the first message, it sends the URLs of the test to the app. The app answers that it is ready.
3. The entry sends each message to the app, and the app sends its reply back.
4. The app sends each call to the entry, and the entry sends the call to the proxy.
5. The app gives its spans to the entry with the reply.

## Make the app use only the URLs of the test

The test shows nothing about a call that goes to a built-in address. Thus the test build of the app must follow these rules:

- It gets the URL of each service and of each model API from the entry, at the start of each test. The ports of the proxies change for each test.
- If 1 URL is missing, it sends an error to the entry, stops, and sends no request. It does not use its built-in address.
- It knows that it is in a test from the build or from the entry, not from the URLs. Else a missing URL looks like normal use.

In the toy shop, `addresses` in [app.js](../../examples/toy-shop-browser/app.js) has the rule. The entry adds the mark `data-test` to the page that it serves. If the page stops, [entry.py](../../examples/toy-shop-browser/entry.py) exits with the code 1, and the first message of the test gives an error.

## Test a browser page

1. Start the live services of the example in a second terminal:

   ```bash
   python3 services.py
   ```

2. In a copy of the example, write the config and register the [egress answer](../../SPEC.md#711-egress-discovery):

   ```bash
   mkdir .nookku && cp config.json .nookku/config.json
   nookku register --file egress.json
   ```

3. Run the script. The entry `browser` starts `google-chrome` with no window. For another Chromium browser, change the command in the config.

   ```bash
   nookku run --script script.jsonl --entry browser --no-evaluate
   ```

To see the page, use the default entry. It starts no browser. At its start, it writes the file `open-page.html` in the folder of the example. Open this file in your browser in 30 seconds after the start of the test. The address of the page is new in each test.

Each call is a row in `backend.jsonl` or `model_api.jsonl` of the [test folder](../reference/glossary.md#test-folder), in the turn of its message.

### A call to another origin

The origin of a page has its port, so each proxy of the test is another origin for the page. A browser lets a page read an answer from another origin only if the answer permits it with `Access-Control-Allow-Origin`. Before a `POST` with a JSON body, the browser also sends a [preflight request](https://fetch.spec.whatwg.org/#cors-preflight-fetch) with the method `OPTIONS`. There are 2 ways:

| Way | What the page gets | Who answers a preflight request |
|---|---|---|
| Through the entry, the default of the example | URLs of its own origin, for example `http://127.0.0.1:9020/<token>/stock` | No part. The browser sends no preflight request to the same origin. |
| Direct, with `--direct` | the URLs of the proxies | The live service. The proxy forwards `OPTIONS` as each other request, and adds no header. |

Use the first way. The second way has these limits:

- The service must permit the origin of the page. If it does not, the page cannot read the answer, and the turn fails. The service gets the `GET` request also in this case.
- The record has 1 more row for a preflight request. The model API proxy reads its empty answer as a defect and gives a false `model_api_error` [finding](../reference/glossary.md#findings) ([results](../../proofs/browser-app/results.json), test `direct`). If your spec has a limit for this class, use the first way.
- The receiver of the test answers only `POST`, so a page cannot send its spans to it.

The first way changes the request: the service sees the headers of the entry, not those of the browser. The entry of the example carries only the method, the path, the body and the `Content-Type`, and it reads the full answer before it gives it to the page. If your app needs another header or a stream, carry it too.

Each site that is open in the browser can send a request to `127.0.0.1`. Thus the entry of the example accepts a request only with its own address in `Host`, and with its own origin or no `Origin`.

Another user of the computer can also connect to `127.0.0.1`, and can send these headers. Thus each path starts with a random token of the run, and the entry refuses a request without it. The entry does not print the token and does not put it in a command line, because other users can read the list of the processes. It writes the address to a file that only you can read, and removes the file at its end.

Keep the 2 checks in your entry. The entry gives the messages of the test to the page, and it can call your live services.

## Test an Android emulator

I did not test these steps. They use the same entry and the same messages as the page.

1. Let the emulator connect to the port of the entry. [`adb reverse`](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md) gives the device a port on its own `127.0.0.1` that goes to the computer. The command is the same for a phone.

   ```bash
   adb reverse tcp:9020 tcp:9020
   ```

   The emulator also reaches the computer at [`10.0.2.2`](https://developer.android.com/studio/run/emulator-networking-address). The entry of the example then refuses the `Host`, so use `adb reverse`, or permit this address in the entry.

2. In the app, read the address of the entry from an extra of the start command. It has the token, for example `http://127.0.0.1:9020/<token>`. Open the WebSocket `ws://127.0.0.1:9020/<token>/socket` with the header `Origin: http://127.0.0.1:9020`. Then follow the messages of `test` in [app.js](../../examples/toy-shop-browser/app.js).
3. Permit HTTP without TLS to `127.0.0.1` in the test build. The [network security configuration](https://developer.android.com/privacy-and-security/security-config) of Android can block it.
4. Start the test with the default entry. In 30 seconds, start the app with the address from `open-page.html`. `--wait` of the entry gives more time.

   ```bash
   address=$(grep -o 'http://[^?]*' open-page.html | head -n 1)
   adb shell am start -n com.example.toyshop/.MainActivity --es entry "${address%/}"
   ```

   This command line shows the token to other users of the computer while it runs. If other users work on the computer, give the address to the app in another way, for example with a file that `adb push` copies.

With an emulator, no browser rule about origins applies to a native app.

## Carry the spans

The app gives its spans to the entry with the reply. The entry sends them to the receiver of the test, and then writes the output line. Another host has another clock, so the entry moves each span:

1. The entry records the time when it sends the message.
2. The app sends the time when it got the message, on its own clock.
3. The entry adds the difference to the start and the end of each span.

`move` and `export` in [entry.py](../../examples/toy-shop-browser/entry.py) have the code. In the proof, the clock of the page was 1 hour behind in one test and 1 hour ahead in another test, and each span was in its turn ([results](../../proofs/browser-app/results.json)). [Connect your own agent](connect-your-agent.md#if-your-app-runs-on-another-host) gives the attributes that a span needs as citation evidence.

## What the test shows

| | Browser page | Emulator or phone |
|---|---|---|
| The messages and the replies | yes, in the [tap record](../reference/glossary.md#tap-record) | yes |
| A call that the app sends to a URL of the test | yes, in the record of its proxy | yes |
| A call to another address, for example of a library in the app | no | no |
| A read in the app, for example from `IndexedDB` or a local file | only a span of the app, which is a statement of the app | the same |
| The build of the app | no. Name the build in the subject digest of a [gate run](gate-a-release.md). | no |
| The look of the page, a click or a gesture | no | no |

- The test does not show that the app made no other call. Check it with the network tools of the browser or of the device.
- The WebSocket takes the place of the input field. A defect in the field or in the view gives no finding.
- An iPhone has no command such as `adb reverse`. The entry listens only on `127.0.0.1`, so the iPhone needs a tunnel. I give no steps for it.
- A page of another site, for example your staging site, is another origin for the entry. I tested only a page that the entry serves.

## Next

- Read the results: [read-the-results.md](read-the-results.md).
- Run the proof on your computer: `uv run python scripts/proof_browser_app.py` ([run-the-proofs.md](../contributing/run-the-proofs.md)).
