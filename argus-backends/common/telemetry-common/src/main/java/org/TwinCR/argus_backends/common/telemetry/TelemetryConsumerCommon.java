/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

package org.TwinCR.argus_backends.common.telemetry;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

import org.TwinCR.argus_backends.common.core.bridge.SseNatsBridge;

import io.nats.client.*;

public abstract class TelemetryConsumerCommon {
    private static final Logger LOGGER = LoggerFactory.getLogger(TelemetryConsumerCommon.class);
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private final ScheduledExecutorService scheduler = Executors.newSingleThreadScheduledExecutor();

    public TelemetryConsumerCommon(Connection conn, SseNatsBridge bridge) {}

    public abstract void acquireSubTopic(String subTopic);
    public abstract void releaseSubTopic(String subTopic);

    public void temporarilyAcquireSubTopic(String subject) {
        acquireSubTopic(subject);

        scheduler.schedule(() -> {
            try {
                releaseSubTopic(subject);
            } catch (Exception ignored) {
            }
        }, 60, TimeUnit.SECONDS);
    }

    /**
     * Format a live command as the rows of the command history (time, command, command_source), the source being
     * defined by the NATS subject, e.g. "HMIControl.tcp_blocker" (same as in the orchestrator)
     */
    protected static byte[] toCommandRow(Message msg, double time) {
        String subject = msg.getSubject();
        return MAPPER.createObjectNode()
            .put("time", time)
            .put("command", new String(msg.getData(), StandardCharsets.UTF_8))
            .put("command_source", subject.substring(subject.indexOf('.') + 1))
            .toString()
            .getBytes(StandardCharsets.UTF_8);
    }

    public abstract void updateNetwork(Optional<String> subject);

    /** Prefix of the NATS subjects of the sub-topics ("<prefix>.<sub-topic>") */
    public abstract String subjectPrefix();

    /** Latest value of each id of a sub-topic, as a JSON array of messages (from Clickhouse) */
    protected abstract String queryLatestValues(String subTopic) throws Exception;

    /**
     * Latest message of each id of a sub-topic, sent to new SSE subscribers before the live messages
     * (TS are only published on change). Empty if they cannot be fetched.
     */
    public List<String> latestPayloads(String subTopic) {
        List<String> payloads = new ArrayList<>();
        try {
            ObjectMapper mapper = new ObjectMapper();
            for (JsonNode item : mapper.readValue(queryLatestValues(subTopic), JsonNode[].class)) {
                payloads.add(mapper.writeValueAsString(item));
            }
        } catch (Exception e) {
            LOGGER.error("Error while fetching latest values for topic {}: {}", subTopic, e);
        }
        return payloads;
    }
}
