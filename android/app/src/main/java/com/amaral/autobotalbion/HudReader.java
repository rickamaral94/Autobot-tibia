package com.amaral.autobotalbion;

import android.graphics.Bitmap;
import android.graphics.Rect;
import com.google.mlkit.vision.text.Text;
import com.amaral.autobotalbion.core.HudHealth;
import com.amaral.autobotalbion.core.InventoryEvidence;
import java.util.ArrayList;

public final class HudReader {
    private HudReader() {}
    public static HudHealth.Reading health(Bitmap bitmap,Text text){
        return HudHealth.read(lines(text),bitmap.getWidth(),bitmap.getHeight(),bitmap::getPixel);
    }
    public static InventoryEvidence.Reading inventory(Bitmap bitmap,Text text){return InventoryEvidence.read(lines(text),bitmap.getWidth(),bitmap.getHeight());}
    private static ArrayList<HudHealth.Line> lines(Text text){
        ArrayList<HudHealth.Line> lines=new ArrayList<>();
        for(Text.TextBlock block:text.getTextBlocks())for(Text.Line line:block.getLines()){
            Rect box=line.getBoundingBox();
            if(box!=null)lines.add(new HudHealth.Line(line.getText(),box.left,box.top,box.right,box.bottom));
        }
        return lines;
    }
}
