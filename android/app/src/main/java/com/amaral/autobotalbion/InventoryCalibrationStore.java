package com.amaral.autobotalbion;

import android.content.Context;
import android.content.SharedPreferences;
import com.amaral.autobotalbion.core.InventoryCalibration;

final class InventoryCalibrationStore {
    private static final String PROFILE = "inventory_control_v1";

    private InventoryCalibrationStore() {}

    static InventoryCalibration load(Context context) {
        return InventoryCalibration.decode(preferences(context).getString(PROFILE, null));
    }

    static boolean save(Context context, InventoryCalibration calibration) {
        return preferences(context).edit().putString(PROFILE, calibration.encode()).commit();
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("inventory_calibration", Context.MODE_PRIVATE);
    }
}
