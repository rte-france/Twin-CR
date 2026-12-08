/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

package org.TwinCR.argus_backends.common.gridmodel;

import org.TwinCR.argus_backends.common.core.util.FileLoader;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Function;

/**
 * Dynamic models of the Dynawo .dyd files (blackBoxModel) and their connections (macroConnect and connect), e.g. the
 * generators synchronized by the DYNModelOmegaRef.
 */
public final class DynamicModels {
    public static final String NETWORK = "NETWORK";
    private static final int MAX_LISTED_NETWORK_IDS = 5;

    public record Model(String id, String lib, String staticId) {}

    /** A connected element: a dynamic model (with its static id, if any), or a network element (model NETWORK) */
    public record Connection(String model, String lib, String staticId) {}

    private record Neighbor(String model, String name) {}

    private final Map<String, Model> modelsById = new HashMap<>();
    private final Map<String, List<Model>> modelsByLib = new TreeMap<>();
    private final Map<String, Set<Neighbor>> neighbors = new HashMap<>();

    private static XMLInputFactory xmlInputFactory() {
        XMLInputFactory factory = XMLInputFactory.newFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        return factory;
    }

    /** The .dyd files of a Dynawo jobs file, as written in it (relative to the jobs file) */
    public static List<String> dydFiles(Path jobFile) {
        List<String> dydFiles = new ArrayList<>();
        try (InputStream is = FileLoader.open(jobFile)) {
            XMLStreamReader reader = xmlInputFactory().createXMLStreamReader(is);
            while (reader.hasNext()) {
                if (reader.next() == XMLStreamConstants.START_ELEMENT && "dynModels".equals(reader.getLocalName())) {
                    dydFiles.add(reader.getAttributeValue(null, "dydFile"));
                }
            }
            reader.close();
        } catch (IOException | XMLStreamException e) {
            throw new IllegalStateException("Failed to read jobs file " + jobFile, e);
        }
        return dydFiles;
    }

    public static DynamicModels load(List<Path> dydFiles) {
        DynamicModels models = new DynamicModels();
        XMLInputFactory factory = xmlInputFactory();
        for (Path dydFile : dydFiles) {
            try (InputStream is = FileLoader.open(dydFile)) {
                XMLStreamReader reader = factory.createXMLStreamReader(is);
                while (reader.hasNext()) {
                    if (reader.next() == XMLStreamConstants.START_ELEMENT) {
                        models.read(reader);
                    }
                }
                reader.close();
            } catch (IOException | XMLStreamException e) {
                throw new IllegalStateException("Failed to read dyd file " + dydFile, e);
            }
        }
        return models;
    }

    private void read(XMLStreamReader reader) {
        switch (reader.getLocalName()) {
            case "blackBoxModel" -> {
                Model model = new Model(reader.getAttributeValue(null, "id"), reader.getAttributeValue(null, "lib"),
                                        reader.getAttributeValue(null, "staticId"));
                modelsById.put(model.id(), model);
                modelsByLib.computeIfAbsent(model.lib(), lib -> new ArrayList<>()).add(model);
            }
            case "macroConnect", "connect" -> {
                Neighbor side1 = new Neighbor(reader.getAttributeValue(null, "id1"), reader.getAttributeValue(null, "name1"));
                Neighbor side2 = new Neighbor(reader.getAttributeValue(null, "id2"), reader.getAttributeValue(null, "name2"));
                neighbors.computeIfAbsent(side1.model(), id -> new LinkedHashSet<>()).add(side2);
                neighbors.computeIfAbsent(side2.model(), id -> new LinkedHashSet<>()).add(side1);
            }
            default -> {}
        }
    }

    public Set<String> libraries() {
        return modelsByLib.keySet();
    }

    public List<Model> models(String lib) {
        return modelsByLib.getOrDefault(lib, List.of());
    }

    /**
     * The elements connected to a model. A network element without name (connect to a NETWORK variable) is skipped,
     * as its static id cannot be known
     */
    public List<Connection> connections(String modelId) {
        List<Connection> connections = new ArrayList<>();
        for (Neighbor neighbor : neighbors.getOrDefault(modelId, Set.of())) {
            if (NETWORK.equals(neighbor.model())) {
                if (neighbor.name() != null) {
                    connections.add(new Connection(NETWORK, null, neighbor.name()));
                }
            } else {
                Model model = modelsById.get(neighbor.model());
                connections.add(new Connection(neighbor.model(), model == null ? null : model.lib(), model == null ? null : model.staticId()));
            }
        }
        return connections;
    }

    /**
     * One table per model library, in the format of the network tables: id, static_id, the number of connected
     * elements with a static id, the connected network elements, and a target_<kind> column (no value) per control kind
     */
    public Map<String, NetworkTableExtractor.NetworkTable> tables(Function<String, Set<String>> controlKinds) {
        Map<String, NetworkTableExtractor.NetworkTable> tables = new LinkedHashMap<>();
        for (Map.Entry<String, List<Model>> entry : modelsByLib.entrySet()) {
            Set<String> kinds = new LinkedHashSet<>();
            entry.getValue().forEach(model -> kinds.addAll(controlKinds.apply(model.id())));

            List<String> columns = new ArrayList<>(List.of("id", "static_id", "connected_elements", "network_elements"));
            kinds.forEach(kind -> columns.add("target_" + kind));

            Map<String, Object[]> rows = new LinkedHashMap<>();
            for (Model model : entry.getValue()) {
                List<Connection> connections = connections(model.id());
                List<String> networkIds = connections.stream().filter(c -> NETWORK.equals(c.model())).map(Connection::staticId).toList();
                Object[] row = new Object[columns.size()];
                row[0] = model.id();
                row[1] = model.staticId();
                row[2] = connections.stream().filter(c -> c.staticId() != null).count();
                row[3] = networkIds.size() <= MAX_LISTED_NETWORK_IDS ? String.join(", ", networkIds) : networkIds.size() + " elements";
                rows.put(model.id(), row);
            }
            tables.put(entry.getKey(), new NetworkTableExtractor.NetworkTable(columns, rows));
        }
        return tables;
    }
}
