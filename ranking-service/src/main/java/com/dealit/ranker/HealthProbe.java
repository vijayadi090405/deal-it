package com.dealit.ranker;

import java.net.HttpURLConnection;
import java.net.URL;

/** Container health probe that checks the local HTTP endpoint, not only the Java process. */
public final class HealthProbe {
    private HealthProbe() {}
    public static void main(String[] args) {
        String port = System.getenv().getOrDefault("RANKER_PORT", "8790");
        try {
            HttpURLConnection connection = (HttpURLConnection) new URL("http://127.0.0.1:" + port + "/health").openConnection();
            connection.setConnectTimeout(1500);
            connection.setReadTimeout(1500);
            connection.setRequestMethod("GET");
            int code = connection.getResponseCode();
            connection.disconnect();
            if (code != 200) System.exit(1);
        } catch (Exception exception) {
            System.exit(1);
        }
    }
}
