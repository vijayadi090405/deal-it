package com.dealit.ranker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/** Transparent, deterministic ranker for values present in retailer search results only. */
public final class Ranker {
    private final ObjectMapper mapper = new ObjectMapper();

    public ArrayNode rank(JsonNode products) {
        ArrayNode output = mapper.createArrayNode();
        if (products == null || !products.isArray() || products.isEmpty()) return output;

        List<Double> prices = new ArrayList<>();
        int maxReviews = 0;
        for (JsonNode p : products) {
            Double price = numeric(p.get("price"));
            if (price != null && price > 0) prices.add(price);
            Integer reviews = integer(p.get("review_count"));
            if (reviews != null && reviews > maxReviews) maxReviews = reviews;
        }
        double min = prices.stream().min(Comparator.naturalOrder()).orElse(0.0);
        double max = prices.stream().max(Comparator.naturalOrder()).orElse(min);
        List<Score> scores = new ArrayList<>();
        for (JsonNode p : products) {
            Double price = numeric(p.get("price"));
            Double rating = numeric(p.get("rating"));
            Integer reviews = integer(p.get("review_count"));
            int known = (price != null ? 1 : 0) + (rating != null ? 1 : 0) + (reviews != null ? 1 : 0);
            double priceScore = price == null ? 0.0 : (max > min ? 1.0 - (price - min) / (max - min) : 0.5);
            double ratingScore = rating == null ? 0.0 : Math.max(0.0, Math.min(5.0, rating)) / 5.0;
            double reviewScore = reviews == null || maxReviews <= 0 ? 0.0 : Math.log1p(Math.max(0, reviews)) / Math.log1p(maxReviews);
            double completeness = known / 3.0;
            double score = priceScore * 0.35 + ratingScore * 0.40 + reviewScore * 0.15 + completeness * 0.10;
            String id = p.path("product_id").asText("");
            scores.add(new Score(id, score));
        }
        scores.sort(Comparator.comparingDouble(Score::score).reversed());
        int position = 1;
        for (Score s : scores) {
            ObjectNode n = mapper.createObjectNode();
            n.put("product_id", s.productId()); n.put("score", Math.round(s.score() * 10000.0) / 10000.0); n.put("rank", position++);
            n.put("method", "value = 35% price position + 40% rating + 15% review-volume log score + 10% data completeness");
            output.add(n);
        }
        return output;
    }

    private static Double numeric(JsonNode n) {
        if (n == null || n.isNull() || n.isMissingNode()) return null;
        if (n.isNumber()) return n.doubleValue();
        if (n.isTextual()) {
            try { return Double.parseDouble(n.asText().replace(",", "").replace("₹", "").trim()); }
            catch (NumberFormatException ignored) { return null; }
        }
        return null;
    }
    private static Integer integer(JsonNode n) {
        Double d = numeric(n);
        return d == null ? null : Math.max(0, d.intValue());
    }
    private record Score(String productId, double score) {}
}
