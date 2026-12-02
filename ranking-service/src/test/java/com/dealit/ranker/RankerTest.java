package com.dealit.ranker;

import static org.junit.jupiter.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import org.junit.jupiter.api.Test;

class RankerTest {
    private final ObjectMapper mapper = new ObjectMapper();
    private final Ranker ranker = new Ranker();

    @Test void returnsEmptyArrayForMissingOrNonArrayInput() {
        assertEquals(0, ranker.rank(null).size());
        assertEquals(0, ranker.rank(mapper.createObjectNode()).size());
    }

    @Test void higherRatingAndLowerPriceInfluenceBestOverallScore() throws Exception {
        ArrayNode products = (ArrayNode) mapper.readTree("""
            [
              {"product_id":"low","price":18000,"rating":4.1,"review_count":900},
              {"product_id":"balanced","price":19000,"rating":4.8,"review_count":9500},
              {"product_id":"premium","price":27000,"rating":4.6,"review_count":1200}
            ]
            """);
        var ranked = ranker.rank(products);
        assertEquals(3, ranked.size());
        assertEquals("balanced", ranked.get(0).get("product_id").asText());
    }

    @Test void missingValuesDoNotCrashAndMethodIsTransparent() throws Exception {
        ArrayNode products = (ArrayNode) mapper.readTree("[{\"product_id\":\"unknown\"},{\"product_id\":\"rated\",\"rating\":4.5}]");
        var ranked = ranker.rank(products);
        assertEquals(2, ranked.size());
        assertTrue(ranked.get(0).get("method").asText().contains("data completeness"));
    }

    @Test void scoresRemainInZeroToOneRange() throws Exception {
        ArrayNode products = (ArrayNode) mapper.readTree("[{\"product_id\":\"a\",\"price\":1000,\"rating\":5,\"review_count\":100},{\"product_id\":\"b\",\"price\":2000,\"rating\":1,\"review_count\":1}]");
        for (var score : ranker.rank(products)) {
            double value = score.get("score").asDouble();
            assertTrue(value >= 0.0 && value <= 1.0);
        }
    }
}
