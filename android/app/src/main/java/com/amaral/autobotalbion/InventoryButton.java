package com.amaral.autobotalbion;

import android.graphics.Bitmap;
import com.amaral.autobotalbion.core.InventoryControl;

public final class InventoryButton {
    private InventoryButton() {}

    public static InventoryControl.Target find(Bitmap bitmap) {
        int width = bitmap.getWidth();
        int height = bitmap.getHeight();
        if (width < 320 || height < 180 || (double) width / height < 1.5 || (double) width / height > 2.1) return null;

        // Pull the search area once instead of calling Bitmap.getPixel across JNI for each sample.
        int left = (int) (width * .80);
        int rows = (int) (height * .21) + 1;
        int stride = width - left;
        int[] pixels = new int[stride * rows];
        bitmap.getPixels(pixels, 0, stride, left, 0, stride, rows);
        return InventoryControl.find(width, height, (x, y) -> pixels[y * stride + x - left]);
    }
}
