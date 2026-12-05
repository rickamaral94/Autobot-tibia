package com.amaral.autobotalbion;
import android.content.*;
import android.os.SystemClock;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.uiautomator.*;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
@RunWith(AndroidJUnit4.class)
public final class CaptureGestureTest {
    private String shell(android.app.UiAutomation automation,String command) throws Exception {
        try(android.os.ParcelFileDescriptor fd=automation.executeShellCommand(command);java.io.InputStream in=new android.os.ParcelFileDescriptor.AutoCloseInputStream(fd);java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream()){
            byte[] buffer=new byte[4096];int n;while((n=in.read(buffer))!=-1)out.write(buffer,0,n);return out.toString("UTF-8");
        }
    }
    @org.junit.After public void exportEvidence() throws Exception {
        if(Session.INSTANCE.report!=null)Session.INSTANCE.report.export(InstrumentationRegistry.getInstrumentation().getTargetContext());
        UiDevice.getInstance(InstrumentationRegistry.getInstrumentation()).setOrientationNatural();
    }
    @Test public void realCaptureOcrGestureAndObservedResult() throws Exception {
        Configurator.getInstance().setUiAutomationFlags(android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
        android.app.UiAutomation automation=InstrumentationRegistry.getInstrumentation().getUiAutomation(android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
        Context context=InstrumentationRegistry.getInstrumentation().getTargetContext();UiDevice device=UiDevice.getInstance(InstrumentationRegistry.getInstrumentation());
        KnowledgeStore bundled=new KnowledgeStore(context);assertTrue("bundled catalogue",bundled.itemCount>10000 && bundled.zoneCount>1000);
        context.startActivity(new Intent(context,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        // Only enable after instrumentation has launched the target package.
        // A previous framework binding may need one explicit rebind on cold boot.
        long until;
        for(int attempt=0;attempt<2 && AlbionAccessibilityService.connected==null;attempt++){
            shell(automation,"settings put secure enabled_accessibility_services ''");
            SystemClock.sleep(1000);
            shell(automation,"settings put secure enabled_accessibility_services com.amaral.autobotalbion/.AlbionAccessibilityService");
            shell(automation,"settings put secure accessibility_enabled 1");
            until=SystemClock.elapsedRealtime()+15000;while(AlbionAccessibilityService.connected==null && SystemClock.elapsedRealtime()<until)SystemClock.sleep(100);
        }
        if(AlbionAccessibilityService.connected==null){System.out.println(shell(automation,"dumpsys accessibility"));System.out.println(shell(automation,"logcat -d -t 120 -s AndroidRuntime AccessibilityManagerService"));}
        assertNotNull("accessibility service",AlbionAccessibilityService.connected);
        context.startActivity(new Intent(context,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
        device.wait(Until.hasObject(By.pkg(context.getPackageName()).depth(0)),10000);
        new UiScrollable(new UiSelector().scrollable(true)).scrollIntoView(new UiSelector().text("Testar captura e toque"));
        UiObject2 start=device.wait(Until.findObject(By.text("Testar captura e toque")),10000);assertNotNull("diagnostic start button",start);start.click();
        device.wait(Until.findObject(By.res("android","button1")),10000);
        UiObject2 choice=device.findObject(By.clazz("android.widget.Spinner"));if(choice==null)choice=device.findObject(By.text(java.util.regex.Pattern.compile("(?i).*single app.*")));if(choice!=null){choice.click();UiObject2 entire=device.wait(Until.findObject(By.textContains("Entire screen")),3000);if(entire!=null)entire.click();}
        // Selection replaces the consent dialog nodes. Re-query before each attempt.
        boolean consented=false;
        for(int attempt=0;attempt<5 && !consented;attempt++){
            try{
                UiObject2 allow=device.wait(Until.findObject(By.res("android","button1")),3000);
                if(allow==null)allow=device.findObject(By.textContains("Start now"));
                if(allow!=null && allow.isEnabled()){allow.click();consented=true;}
            }catch(StaleObjectException changed){SystemClock.sleep(200);}
        }
        assertTrue("media projection consent",consented);
        until=SystemClock.elapsedRealtime()+70000;while(Session.INSTANCE.confirmed<1 && SystemClock.elapsedRealtime()<until)SystemClock.sleep(200);
        assertEquals(Session.INSTANCE.status+": "+Session.INSTANCE.detail,1,Session.INSTANCE.confirmed);
        assertEquals(1,Session.INSTANCE.gestures);assertTrue(Session.INSTANCE.frames>=2);
        int oldEpoch=Session.INSTANCE.epoch,oldFrames=Session.INSTANCE.frames;device.setOrientationLeft();
        until=SystemClock.elapsedRealtime()+30000;while((Session.INSTANCE.epoch<=oldEpoch || Session.INSTANCE.frames<=oldFrames) && SystemClock.elapsedRealtime()<until)SystemClock.sleep(200);
        assertTrue("rotation invalidates old geometry",Session.INSTANCE.epoch>oldEpoch);
        assertTrue("capture continues after resize",Session.INSTANCE.frames>oldFrames);assertEquals(1,Session.INSTANCE.gestures);
        context.startService(new Intent(context,CaptureService.class).setAction(CaptureService.STOP));
        until=SystemClock.elapsedRealtime()+5000;while(Session.INSTANCE.active && SystemClock.elapsedRealtime()<until)SystemClock.sleep(100);
        assertFalse(Session.INSTANCE.active);int count=Session.INSTANCE.gestures;long stoppedToken=Session.INSTANCE.token;SystemClock.sleep(1500);assertEquals(count,Session.INSTANCE.gestures);
        assertEquals("Sessão interrompida.",Session.INSTANCE.detail);
        Session.INSTANCE.stop("Late projection callback");assertEquals("Sessão interrompida.",Session.INSTANCE.detail);assertEquals(stoppedToken,Session.INSTANCE.token);
    }
}
