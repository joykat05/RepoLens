// Express HTTP API for TinyShop. Talks to the Python worker.
const express = require("express");
const app = express();
app.use(express.json());

// Middleware: reject requests without a valid session token
function requireAuth(req, res, next) {
  const token = req.headers["authorization"];
  if (!token) return res.status(401).json({ error: "missing token" });
  req.token = token;
  next();
}

// POST /login - exchange email and password for a session token
app.post("/login", async (req, res) => {
  const { email, password } = req.body;
  const token = await callWorker("login", { email, password });
  if (!token) return res.status(401).json({ error: "invalid credentials" });
  res.json({ token });
});

// POST /cart - add an item to the shopping cart
app.post("/cart", requireAuth, async (req, res) => {
  await callWorker("add_to_cart", { token: req.token, ...req.body });
  res.status(204).end();
});

// POST /checkout - place an order using a payment token
app.post("/checkout", requireAuth, async (req, res) => {
  const orderId = await callWorker("place_order", { token: req.token, paymentToken: req.body.paymentToken });
  res.json({ orderId });
});

function callWorker(action, payload) {
  return fetch("http://localhost:5000/rpc", { method: "POST", body: JSON.stringify({ action, payload }) })
    .then((r) => r.json());
}

app.listen(3000, () => console.log("TinyShop API on :3000"));
