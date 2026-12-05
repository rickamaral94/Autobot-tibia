package com.amaral.autobotalbion;

import android.content.Context;
import com.amaral.autobotalbion.core.Evidence;
import com.amaral.autobotalbion.core.HudHealth;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

public final class KnowledgeStore {
    private static final Pattern CLOCK = Pattern.compile("\\b[0-9]{1,2}:[0-9]{2}\\b");
    public record Zone(String id, String name, String color) {}
    public final int itemCount, zoneCount;
    public final String atlasRevision;
    private final Map<String, Zone> zonesByName = new HashMap<>();
    private final Map<String, List<Zone>> returns = new HashMap<>();

    public KnowledgeStore(Context context) throws IOException, JSONException {
        JSONObject root;
        try (InputStream input = context.getAssets().open("catalog.json");
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) output.write(buffer, 0, read);
            root = new JSONObject(new String(output.toByteArray(), StandardCharsets.UTF_8));
        }
        JSONArray areas = root.getJSONArray("zones");
        zoneCount = areas.length();
        itemCount = root.getJSONArray("items").length();
        atlasRevision = root.getJSONObject("source").getString("revision");
        Map<String, Zone> zonesById = new HashMap<>();
        Set<String> ambiguousNames = new HashSet<>();
        for (int i = 0; i < areas.length(); i++) {
            JSONObject area = areas.getJSONObject(i);
            Zone zone = new Zone(area.getString("id"), area.getString("name"), area.optString("zone_color"));
            zonesById.put(zone.id(), zone);
            String key = Evidence.normal(zone.name());
            if (zonesByName.putIfAbsent(key, zone) != null) ambiguousNames.add(key);
        }
        ambiguousNames.forEach(zonesByName::remove);

        JSONObject routes = root.getJSONObject("return_routes");
        var origins = routes.keys();
        while (origins.hasNext()) {
            String origin = origins.next();
            JSONArray ids = routes.getJSONArray(origin);
            List<Zone> route = new ArrayList<>();
            for (int i = 0; i < ids.length(); i++) {
                Zone step = zonesById.get(ids.getString(i));
                if (step == null) throw new JSONException("Região de retorno ausente no atlas.");
                route.add(step);
            }
            if (route.isEmpty() || !route.get(0).id().equals(origin)) {
                throw new JSONException("Origem de retorno inconsistente no atlas.");
            }
            returns.put(origin, List.copyOf(route));
        }
    }

    public String zone(List<HudHealth.Line> lines, int width, int height) {
        Zone found = null;
        for (HudHealth.Line line : lines) {
            // The region name on the validated landscape HUD sits above the minimap.
            if (line.left() < width * .65 || line.bottom() > height * .12) continue;
            String name = Evidence.normal(CLOCK.matcher(line.text()).replaceAll(""));
            Zone candidate = zonesByName.get(name);
            if (candidate == null) continue;
            if (found != null && !found.id().equals(candidate.id())) return null;
            found = candidate;
        }
        return found == null ? null : found.name();
    }

    public List<Zone> returnRoute(String zoneName) {
        if (zoneName == null) return List.of();
        Zone zone = zonesByName.get(Evidence.normal(zoneName));
        return zone == null ? List.of() : returns.getOrDefault(zone.id(), List.of());
    }
}
