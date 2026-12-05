package com.amaral.autobotalbion.core;

import java.util.ArrayList;
import java.util.List;
import java.util.function.IntBinaryOperator;

/** Finds a circular inventory control by its rim, inner face, and contrasting glyph. */
public final class InventoryControl {
    private static final double[] RIM_RADII = {.79, .89, .98};
    private static final int ANGLES = 16;

    public record Target(int x, int y, int radius, int rimSectors, int faceSamples, int glyphSamples) {
        private int score() {
            return 15 * rimSectors + 10 * faceSamples + glyphSamples;
        }

        public boolean sameLocation(Target other) {
            if (other == null) return false;
            int tolerance = Math.max(3, radius / 3);
            return Math.abs(radius - other.radius) <= tolerance
                    && Math.hypot(x - other.x, y - other.y) <= tolerance;
        }
    }

    private InventoryControl() {}

    public static Target find(int width, int height, IntBinaryOperator pixel) {
        double aspect = (double) width / height;
        if (aspect < 1.5 || aspect > 2.1) return null;

        int step = Math.max(2, (int) (height * .004));
        List<Target> candidates = new ArrayList<>();
        Target best = null;
        for (int radius = Math.max(7, (int) (height * .029)); radius <= height * .05; radius += step) {
            int[] rimX = new int[ANGLES * RIM_RADII.length];
            int[] rimY = new int[rimX.length];
            int[] faceX = new int[ANGLES / 2];
            int[] faceY = new int[faceX.length];
            for (int i = 0; i < ANGLES; i++) {
                double angle = 2 * Math.PI * i / ANGLES;
                for (int j = 0; j < RIM_RADII.length; j++) {
                    int index = i * RIM_RADII.length + j;
                    rimX[index] = (int) Math.rint(radius * RIM_RADII[j] * Math.cos(angle));
                    rimY[index] = (int) Math.rint(radius * RIM_RADII[j] * Math.sin(angle));
                }
                if (i % 2 == 0) {
                    faceX[i / 2] = (int) Math.rint(radius * .56 * Math.cos(angle));
                    faceY[i / 2] = (int) Math.rint(radius * .56 * Math.sin(angle));
                }
            }
            for (int y = radius + 1; y < height * .15; y += step) {
                for (int x = (int) (width * .86); x < Math.min(width - radius - 1, (int) (width * .989)); x += step) {
                    int face = 0;
                    for (int i = 0; i < faceX.length; i++) {
                        if (redFace(pixel.applyAsInt(x + faceX[i], y + faceY[i]))) face++;
                    }
                    if (face < 4) continue;
                    int rim = 0;
                    for (int i = 0; i < rimX.length; i += RIM_RADII.length) {
                        for (int j = i; j < i + RIM_RADII.length; j++) {
                            if (goldRim(pixel.applyAsInt(x + rimX[j], y + rimY[j]))) {
                                rim++;
                                break;
                            }
                        }
                    }
                    if (rim < 12) continue;
                    int glyph = 0;
                    for (int dy = -2; dy <= 2; dy++) {
                        for (int dx = -2; dx <= 2; dx++) {
                            int color = pixel.applyAsInt(x + (int) Math.rint(radius * dx * .13),
                                    y + (int) Math.rint(radius * dy * .13));
                            if (red(color) >= 165 && green(color) >= 120 && red(color) - blue(color) >= 40) glyph++;
                        }
                    }
                    if (glyph < 5) continue;
                    Target candidate = new Target(x, y, radius, rim, face, glyph);
                    candidates.add(candidate);
                    if (best == null || candidate.score() > best.score()) best = candidate;
                }
            }
        }
        if (best == null) return null;
        for (Target candidate : candidates) {
            if (candidate.score() >= best.score() - 25
                    && Math.hypot(candidate.x() - best.x(), candidate.y() - best.y()) > best.radius()) return null;
        }
        return best;
    }

    private static boolean redFace(int color) {
        int r = red(color);
        return r >= 48 && 100 * r >= 155 * green(color) && 100 * r >= 165 * blue(color);
    }

    private static boolean goldRim(int color) {
        int r = red(color), g = green(color), b = blue(color);
        return r >= 140 && g >= 86 && r >= g && 100 * g >= 155 * b && r - b >= 70;
    }

    private static int red(int color) { return color >> 16 & 255; }
    private static int green(int color) { return color >> 8 & 255; }
    private static int blue(int color) { return color & 255; }
}
