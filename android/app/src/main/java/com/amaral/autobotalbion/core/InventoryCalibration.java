package com.amaral.autobotalbion.core;

import java.util.function.IntBinaryOperator;

/** A visual reference for one user-selected control, within one layout. */
public final class InventoryCalibration {
    private static final int GRID = 9;
    private static final int SAMPLE_COUNT = GRID * GRID;
    private final int width, height, x, y;
    private final int[] reference;

    public record Point(int x, int y) {}

    private InventoryCalibration(int width, int height, int x, int y, int[] reference) {
        this.width = width;
        this.height = height;
        this.x = x;
        this.y = y;
        this.reference = reference;
    }

    public static InventoryCalibration mark(int width, int height, int x, int y, IntBinaryOperator pixels) {
        if (!valid(width, height, x, y)) return null;
        int[] reference = read(height, x, y, pixels);
        int minimum = 255;
        int maximum = 0;
        for (int color : reference) {
            int luminance = (3 * (color >> 16 & 255) + 6 * (color >> 8 & 255) + (color & 255)) / 10;
            minimum = Math.min(minimum, luminance);
            maximum = Math.max(maximum, luminance);
        }
        if (maximum - minimum < 48) return null;
        return new InventoryCalibration(width, height, x, y, reference);
    }

    public Point match(int currentWidth, int currentHeight, IntBinaryOperator pixels) {
        // Refuse unknown capture transforms rather than searching for another icon.
        if (currentWidth != width || currentHeight != height) return null;
        int[] live = read(height, x, y, pixels);
        int close = 0;
        int totalDifference = 0;
        for (int i = 0; i < SAMPLE_COUNT; i++) {
            int difference = colorDifference(reference[i], live[i]);
            totalDifference += difference;
            if (difference <= 43) close++;
        }
        return close >= 68 && totalDifference <= 27 * SAMPLE_COUNT ? new Point(x, y) : null;
    }

    public String encode() {
        StringBuilder value = new StringBuilder("1,").append(width).append(',').append(height)
                .append(',').append(x).append(',').append(y);
        for (int color : reference) value.append(',').append(color);
        return value.toString();
    }

    public static InventoryCalibration decode(String value) {
        if (value == null || value.length() > 1024) return null;
        String[] fields = value.split(",", -1);
        if (fields.length != 5 + SAMPLE_COUNT || !fields[0].equals("1")) return null;
        try {
            int width = Integer.parseInt(fields[1]), height = Integer.parseInt(fields[2]);
            int x = Integer.parseInt(fields[3]), y = Integer.parseInt(fields[4]);
            if (!valid(width, height, x, y)) return null;
            int[] reference = new int[SAMPLE_COUNT];
            for (int i = 0; i < SAMPLE_COUNT; i++) {
                int color = Integer.parseInt(fields[i + 5]);
                if (color < 0 || color > 0xffffff) return null;
                reference[i] = color;
            }
            return new InventoryCalibration(width, height, x, y, reference);
        } catch (NumberFormatException malformed) {
            return null;
        }
    }

    private static boolean valid(int width, int height, int x, int y) {
        if (width < 320 || width > 1280 || height < 180 || height > width) return false;
        int margin = 4 * spacing(height) + 1;
        return x >= margin && x < width - margin && y >= margin && y < height - margin;
    }

    private static int spacing(int height) {
        return Math.max(1, Math.round(height / 240f));
    }

    private static int[] read(int height, int x, int y, IntBinaryOperator pixels) {
        int step = spacing(height);
        int[] samples = new int[SAMPLE_COUNT];
        int index = 0;
        for (int dy = -4; dy <= 4; dy++) {
            for (int dx = -4; dx <= 4; dx++) {
                int red = 0, green = 0, blue = 0;
                for (int row = -1; row <= 1; row++) {
                    for (int col = -1; col <= 1; col++) {
                        int color = pixels.applyAsInt(x + dx * step + col, y + dy * step + row);
                        red += color >> 16 & 255;
                        green += color >> 8 & 255;
                        blue += color & 255;
                    }
                }
                samples[index++] = (red / 9 << 16) | (green / 9 << 8) | (blue / 9);
            }
        }
        return samples;
    }

    private static int colorDifference(int a, int b) {
        return Math.max(Math.abs((a >> 16 & 255) - (b >> 16 & 255)),
                Math.max(Math.abs((a >> 8 & 255) - (b >> 8 & 255)),
                        Math.abs((a & 255) - (b & 255))));
    }
}
