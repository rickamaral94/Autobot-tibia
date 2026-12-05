package com.amaral.autobotalbion;
import android.content.*;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import org.json.JSONObject;
import java.util.zip.ZipFile;
import android.os.SystemClock;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.uiautomator.*;
import java.util.regex.Pattern;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
@RunWith(AndroidJUnit4.class)
public final class InspectionFlowTest {
    private void shell(android.app.UiAutomation a,String command) throws Exception {try(var fd=a.executeShellCommand(command);var in=new android.os.ParcelFileDescriptor.AutoCloseInputStream(fd)){byte[] b=new byte[4096];while(in.read(b)!=-1){}}}
    @Test public void nativeGestureOpensSyntheticInventoryAndReadsCargoOnce() throws Exception {
        Configurator.getInstance().setUiAutomationFlags(android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
        var inst=InstrumentationRegistry.getInstrumentation();var automation=inst.getUiAutomation(android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);var context=inst.getTargetContext();var device=UiDevice.getInstance(inst);
        device.setOrientationNatural();int oldW=device.getDisplayWidth(),oldH=device.getDisplayHeight(),oldDensity=context.getResources().getDisplayMetrics().densityDpi;
        try{
            shell(automation,"wm size 1280x720");shell(automation,"wm density 160");
            context.startActivity(new Intent(context,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
            // UiAutomation can disconnect the previous test's service while its Java instance remains cached.
            // Always establish a fresh native binding before testing this independent capture session.
            shell(automation,"settings put secure enabled_accessibility_services ''");
            long unbound=SystemClock.elapsedRealtime()+5000;while(AlbionAccessibilityService.connected!=null && SystemClock.elapsedRealtime()<unbound)SystemClock.sleep(100);
            for(int i=0;i<2;i++){
                shell(automation,"settings put secure enabled_accessibility_services ''");SystemClock.sleep(1000);
                shell(automation,"settings put secure enabled_accessibility_services com.amaral.autobotalbion/.AlbionAccessibilityService");shell(automation,"settings put secure accessibility_enabled 1");
                long end=SystemClock.elapsedRealtime()+15000;while((AlbionAccessibilityService.connected==null || AlbionAccessibilityService.connected.foregroundBounds()==null) && SystemClock.elapsedRealtime()<end)SystemClock.sleep(100);
                if(AlbionAccessibilityService.connected!=null && AlbionAccessibilityService.connected.foregroundBounds()!=null)break;
            }
            assertNotNull(AlbionAccessibilityService.connected);
            // Teach the real production activity using an app-owned screenshot with two circular controls.
            Session.INSTANCE.diagnostic = false;
            Session.INSTANCE.report = new ReportStore(context);
            Bitmap reference = Bitmap.createBitmap(1280, 720, Bitmap.Config.ARGB_8888);
            try {
                InspectionScene.draw(new Canvas(reference), 1280, 720, false);
                Session.INSTANCE.report.evidence(new JSONObject().put("inventory_open", false)
                        .put("hud", new JSONObject()), reference);
            } finally {
                reference.recycle();
            }
            tapButton(device, "Calibrar botão do inventário");
            UiObject2 preview = device.wait(Until.findObject(By.desc("Captura do Albion para marcar o botão do inventário")), 10000);
            assertNotNull("calibration preview", preview);
            android.graphics.Rect area = preview.getVisibleBounds();
            float scale = Math.min(area.width() / 1280f, area.height() / 720f);
            float left = area.left + (area.width() - 1280 * scale) / 2;
            float top = area.top + (area.height() - 720 * scale) / 2;
            device.click(Math.round(left + 1169 * scale), Math.round(top + 54 * scale));
            UiObject2 save = device.wait(Until.findObject(By.text("Salvar botão marcado").enabled(true)), 10000);
            assertNotNull("marked control enables saving", save);
            save.click();
            assertTrue("calibration screen closes after saving", device.wait(
                    Until.gone(By.desc("Captura do Albion para marcar o botão do inventário")), 10000));
            assertNotNull("persisted user-selected calibration", InventoryCalibrationStore.load(context));
            UiObject2 start=device.wait(Until.findObject(By.text("Testar inspeção automática")),2000);
            if(start==null){new UiScrollable(new UiSelector().scrollable(true)).scrollIntoView(new UiSelector().text("Testar inspeção automática"));start=device.wait(Until.findObject(By.text("Testar inspeção automática")),10000);}
            long previousToken=Session.INSTANCE.token;
            assertNotNull(start);start.click();device.wait(Until.findObject(By.res("android","button1")),10000);
            UiObject2 spinner=device.findObject(By.clazz("android.widget.Spinner"));if(spinner==null)spinner=device.findObject(By.text(Pattern.compile("(?i).*single app.*")));
            if(spinner!=null){spinner.click();UiObject2 entire=device.wait(Until.findObject(By.textContains("Entire screen")),3000);if(entire!=null)entire.click();}
            boolean allowed=false;for(int i=0;i<5 && !allowed;i++){try{UiObject2 allow=device.wait(Until.findObject(By.res("android","button1")),3000);if(allow!=null && allow.isEnabled()){allow.click();allowed=true;}}catch(StaleObjectException changed){SystemClock.sleep(200);}}
            assertTrue(allowed);
            long begun=SystemClock.elapsedRealtime()+10000;while((Session.INSTANCE.token<=previousToken || !Session.INSTANCE.active || !Session.INSTANCE.inspection) && SystemClock.elapsedRealtime()<begun)SystemClock.sleep(50);
            assertTrue("new inspection session started",Session.INSTANCE.token>previousToken && Session.INSTANCE.active && Session.INSTANCE.inspection && Session.INSTANCE.diagnostic);
            // First immersive launch may show an Android-owned tutorial above the fixture.
            // Dismiss that tutorial through the test driver; the app must keep blocking system windows.
            UiObject2 tutorial=device.wait(Until.findObject(By.res("android","immersive_cling_confirm")),5000);
            if(tutorial==null)tutorial=device.findObject(By.pkg("android").text(Pattern.compile("(?i)(got it|entendi)")));
            if(tutorial!=null)tutorial.click();
            long end=SystemClock.elapsedRealtime()+80000;while(Session.INSTANCE.confirmed<1 && SystemClock.elapsedRealtime()<end)SystemClock.sleep(200);
            System.out.println("INSPECTION_STATE foreground="+Session.INSTANCE.foreground+" activity="+Session.INSTANCE.activity+" active="+Session.INSTANCE.active+" visible="+Session.INSTANCE.contentVisible+" frames="+Session.INSTANCE.frames+" detail="+Session.INSTANCE.detail);
            assertEquals(Session.INSTANCE.detail,1,Session.INSTANCE.confirmed);assertEquals("inspection dispatch count",1,Session.INSTANCE.gestures);SystemClock.sleep(1800);assertEquals("inspection dispatch count",1,Session.INSTANCE.gestures);
            try (ZipFile report = new ZipFile(Session.INSTANCE.report.export(context))) {
                assertNotNull("first post-gesture frame is retained", report.getEntry("first-after-gesture.jpg"));
                try (var input = report.getInputStream(report.getEntry("report.json"))) {
                    JSONObject observation = new JSONObject(new String(input.readAllBytes(),
                            java.nio.charset.StandardCharsets.UTF_8)).getJSONObject("observation");
                    assertTrue("open panel covers the live zone", observation.isNull("zone"));
                    assertEquals("Yew Wood", observation.getString("planning_zone"));
                    assertTrue("origin is previous frame evidence", observation.getLong("planning_zone_age_ms") > 0);
                    assertEquals("Lymhurst", observation.getJSONObject("return_route").getString("next_zone"));
                    assertEquals(243d, observation.getDouble("planning_load"), .01);
                }
            }
        }finally{
            Session.INSTANCE.stop("Inspection test stopped");context.stopService(new Intent(context,CaptureService.class));SystemClock.sleep(1000);
            if(Session.INSTANCE.inspection && Session.INSTANCE.report!=null)Session.INSTANCE.report.export(context);
            shell(automation,"wm size "+oldW+"x"+oldH);shell(automation,"wm density "+oldDensity);device.setOrientationNatural();
        }
    }
    private void tapButton(UiDevice device, String text) throws Exception {
        UiObject2 button = device.wait(Until.findObject(By.text(text)), 2000);
        if (button == null) {
            new UiScrollable(new UiSelector().scrollable(true)).scrollIntoView(new UiSelector().text(text));
            button = device.wait(Until.findObject(By.text(text)), 10000);
        }
        assertNotNull(text, button);
        button.click();
    }

}
