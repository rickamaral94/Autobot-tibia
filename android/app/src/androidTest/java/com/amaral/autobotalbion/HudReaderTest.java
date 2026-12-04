package com.amaral.autobotalbion;
import android.graphics.*;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import com.amaral.autobotalbion.core.HudHealth;
import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.*;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;
import java.util.concurrent.TimeUnit;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
@RunWith(AndroidJUnit4.class)
public final class HudReaderTest {
    @Test public void localOcrReadsUnlabeledHealthAndRejectsMana() throws Exception {
        Bitmap bitmap=Bitmap.createBitmap(1280,720,Bitmap.Config.ARGB_8888);Canvas canvas=new Canvas(bitmap);canvas.drawColor(Color.DKGRAY);
        Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);p.setColor(Color.rgb(206,69,53));canvas.drawRect(95,40,340,82,p);
        p.setColor(Color.rgb(40,121,200));canvas.drawRect(95,84,340,118,p);
        p.setColor(Color.WHITE);p.setTypeface(Typeface.create(Typeface.SANS_SERIF,Typeface.BOLD));p.setTextSize(26);canvas.drawText("2227/2227",120,72,p);p.setTextSize(22);canvas.drawText("241/241",125,110,p);
        p.setTextSize(26);canvas.drawText("999/999",120,620,p);
        TextRecognizer recognizer=TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
        try{
            Text text=Tasks.await(recognizer.process(InputImage.fromBitmap(bitmap,0)),30,TimeUnit.SECONDS);
            HudHealth.Reading reading=HudReader.health(bitmap,text);assertNotNull(text.getText(),reading);
            assertEquals(2227,reading.current());assertEquals(2227,reading.maximum());assertEquals(100,reading.percent(),.001);
        }finally{recognizer.close();bitmap.recycle();}
    }
}
