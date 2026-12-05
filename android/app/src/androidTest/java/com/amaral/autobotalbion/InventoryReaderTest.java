package com.amaral.autobotalbion;
import android.graphics.*;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.*;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;
import java.util.concurrent.TimeUnit;
import java.util.zip.ZipFile;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
@RunWith(AndroidJUnit4.class)
public final class InventoryReaderTest {
    private byte[] bytes(java.io.InputStream in) throws Exception {try(in;var out=new java.io.ByteArrayOutputStream()){byte[] b=new byte[4096];int n;while((n=in.read(b))!=-1)out.write(b,0,n);return out.toByteArray();}}
    @Test public void readsPairedCargoAndExportsImageWithMatchingObservation() throws Exception {
        Bitmap bitmap=Bitmap.createBitmap(1280,720,Bitmap.Config.ARGB_8888);InspectionScene.draw(new Canvas(bitmap),1280,720,true);
        TextRecognizer recognizer=TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
        try{
            Text text=Tasks.await(recognizer.process(InputImage.fromBitmap(bitmap,0)),30,TimeUnit.SECONDS);
            var r=HudReader.inventory(bitmap,text);assertNotNull(text.getText(),r);assertEquals(7,r.current(),.001);assertEquals(243,r.secondary(),.001);assertEquals(243,r.effective(),.001);
            var context=InstrumentationRegistry.getInstrumentation().getTargetContext();java.io.File base=new java.io.File(context.getCacheDir(),"paired-fixture"),files=new java.io.File(base,"files"),cache=new java.io.File(base,"cache");files.mkdirs();cache.mkdirs();
            android.content.Context isolated=new android.content.ContextWrapper(context){@Override public java.io.File getFilesDir(){return files;}@Override public java.io.File getCacheDir(){return cache;}};
            ReportStore store=new ReportStore(isolated);
            store.evidence(new JSONObject().put("frame_index",1).put("health",20),bitmap);
            bitmap.eraseColor(Color.GREEN);store.evidence(new JSONObject().put("frame_index",2).put("health",100),bitmap);
            try(ZipFile zip=new ZipFile(store.export(isolated))){
                JSONObject report=new JSONObject(new String(bytes(zip.getInputStream(zip.getEntry("report.json"))),java.nio.charset.StandardCharsets.UTF_8));
                assertTrue(report.getBoolean("evidence_paired"));assertEquals(2,report.getJSONObject("observation").getInt("frame_index"));
                Bitmap image=BitmapFactory.decodeStream(zip.getInputStream(zip.getEntry("latest.jpg")));int p=image.getPixel(100,100);assertTrue(Color.green(p)>230 && Color.red(p)<30);image.recycle();
            }
        }finally{recognizer.close();bitmap.recycle();}
    }
}
