package com.dealit.ranker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;

/** Small JDK HTTP service to keep the ranking policy isolated and unit-testable. */
public final class RankerServer {
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private RankerServer() {}

    public static void main(String[] args) throws IOException {
        int port = Integer.parseInt(System.getenv().getOrDefault("RANKER_PORT", "8790"));
        HttpServer server = HttpServer.create(new InetSocketAddress(System.getenv().getOrDefault("RANKER_HOST", "127.0.0.1"), port), 32);
        Ranker ranker = new Ranker();
        server.createContext("/health", exchange -> respond(exchange, 200, "{\"ok\":true,\"service\":\"dealit-ranker\",\"version\":\"1.0.0\"}"));
        server.createContext("/rank", exchange -> {
            if (!"POST".equalsIgnoreCase(exchange.getRequestMethod())) {
                respond(exchange, 405, "{\"error\":\"POST required\"}"); return;
            }
            try {
                JsonNode body = MAPPER.readTree(exchange.getRequestBody());
                ObjectNode result = MAPPER.createObjectNode();
                var ranked = ranker.rank(body.path("products"));
                result.set("ranked", ranked);
                result.put("engine", "Java deterministic ranker");
                System.out.println("rank_request product_count=" + ranked.size());
                respond(exchange, 200, MAPPER.writeValueAsString(result));
            } catch (Exception ex) {
                respond(exchange, 400, "{\"error\":\"Invalid JSON payload\"}");
            }
        });
        server.setExecutor(Executors.newFixedThreadPool(4));
        server.start();
        System.out.println("Deal-It ranking service listening on " + server.getAddress());
    }

    private static void respond(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        exchange.getResponseHeaders().set("Cache-Control", "no-store");
        exchange.getResponseHeaders().set("X-Content-Type-Options", "nosniff");
        exchange.sendResponseHeaders(status, bytes.length);
        try (var out = exchange.getResponseBody()) { out.write(bytes); }
    }
}
