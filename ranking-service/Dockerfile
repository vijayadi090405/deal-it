FROM maven:3.9-eclipse-temurin-17 AS build
WORKDIR /src
COPY pom.xml .
COPY src ./src
RUN mvn -B -q test package
FROM eclipse-temurin:17-jre
WORKDIR /app
RUN useradd --system --uid 10001 dealit
COPY --from=build /src/target/ranking-service-1.0.0.jar /app/ranking-service.jar
USER 10001
EXPOSE 8790
ENV RANKER_HOST=0.0.0.0 RANKER_PORT=8790
HEALTHCHECK --interval=20s --timeout=3s --retries=3 CMD ["java", "-cp", "/app/ranking-service.jar", "com.dealit.ranker.HealthProbe"]
ENTRYPOINT ["java", "-jar", "/app/ranking-service.jar"]
