// The toy shop app. Its loop runs in the page: it reads the stock, asks the model and replies.

// The built-in addresses of the live services. The page uses them only outside a test.
const LIVE = { stock: "http://127.0.0.1:9021", model: "http://127.0.0.1:9021/v1" };

// The page is in a test if the entry of the test serves it: the entry adds this mark to the HTML.
const inTest = document.documentElement.hasAttribute("data-test");
// The clock of the page. `skew` makes it wrong on purpose, as the clock of another device can be.
const skew = Number(new URLSearchParams(location.search).get("skew") || 0);
const now = () => Date.now() + skew * 1000;

const show = (text) => { document.getElementById("status").textContent = text; };

// The URLs of a test. If one is missing, the page stops. It does not use a built-in address.
function addresses(given) {
  for (const name of Object.keys(LIVE)) {
    if (!given || typeof given[name] !== "string" || !given[name]) {
      throw new Error(`the test gives no URL for the service ${name}`);
    }
  }
  return given;
}

async function call(url, options) {
  const answer = await fetch(url, options);
  // The message has no URL: in a test, the URL holds the token of the entry.
  if (!answer.ok) throw new Error(`a service gave the status ${answer.status}`);
  return answer.json();
}

async function reply(urls, message, spans) {
  const item = message.toLowerCase().match(/teapot|mug|lamp/)?.[0];
  if (!item) return "I can tell you the stock of a teapot, a mug or a lamp.";
  const start = now();
  const stock = await call(`${urls.stock}/stock/${item}`);
  spans.push({
    name: "execute_tool check_stock",
    start,
    end: now(),
    attributes: {
      "gen_ai.operation.name": "execute_tool",
      "gen_ai.tool.name": "check_stock",
      "gen_ai.tool.call.arguments": JSON.stringify({ item }),
      "gen_ai.tool.call.result": JSON.stringify(stock),
    },
  });
  const answer = await call(`${urls.model}/chat/completions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      model: "toy-shop",
      messages: [{ role: "user", content: `${item}: ${stock.left} left` }],
    }),
  });
  return answer.choices[0].message.content;
}

function add(message, answer) {
  const line = document.createElement("li");
  line.textContent = `${message} → ${answer.reply ?? answer.error}`;
  document.getElementById("turns").append(line);
}

function test() {
  // The path of the page starts with the token of the entry, so the address is relative to it.
  const socket = new WebSocket(new URL("socket", location.href.replace(/^http/, "ws")));
  const send = (value) => socket.send(JSON.stringify(value));
  let urls = null;

  socket.onmessage = async (event) => {
    const got = now();
    const data = JSON.parse(event.data);
    if (data.type === "start") {
      try {
        urls = addresses(data.urls);
      } catch (e) {
        show(`The page stopped: ${e.message}.`);
        send({ type: "stopped", error: e.message });
        socket.close();
        return;
      }
      show("The page is in a test.");
      send({ type: "ready" });
    } else if (data.type === "message" && urls) {
      const spans = [];
      const answer = { type: "reply", id: data.id, got, spans };
      try {
        answer.reply = await reply(urls, data.message, spans);
      } catch (e) {
        answer.error = e.message;
      }
      add(data.message, answer);
      send(answer);
    }
  };
  socket.onclose = () => { if (urls) show("The test ended."); };
}

const form = document.getElementById("ask");
if (inTest) {
  form.remove();
  show("The page waits for the test.");
  test();
} else {
  form.onsubmit = async (event) => {
    event.preventDefault();
    const message = form.elements.message.value;
    try {
      add(message, { reply: await reply(LIVE, message, []) });
    } catch (e) {
      add(message, { error: e.message });
    }
  };
}
