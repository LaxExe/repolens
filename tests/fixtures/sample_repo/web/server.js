// Minimal HTTP server for the sample app.
const http = require("http");

const PORT = 3000;

export const handleRequest = async (req, res) => {
  res.writeHead(200, { "Content-Type": "text/plain" });
  res.end("ok");
};

class Router {
  constructor() {
    this.routes = {};
  }

  register(path, handler) {
    this.routes[path] = handler;
  }

  dispatch(req, res) {
    const handler = this.routes[req.url] || handleRequest;
    return handler(req, res);
  }
}

function startServer() {
  const router = new Router();
  return http.createServer((req, res) => router.dispatch(req, res)).listen(PORT);
}

module.exports = { Router, startServer };
