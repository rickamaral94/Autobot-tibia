package com.amaral.autobotalbion;
import android.graphics.Bitmap;
import android.graphics.Rect;
/** Odin landscape profile. Requires independent HUD and zone evidence at caller. */
public final class InventoryButton {
    private InventoryButton() {}
    public static Rect find(Bitmap bitmap){
        int w=bitmap.getWidth(),h=bitmap.getHeight();double aspect=(double)w/h;if(aspect<1.5 || aspect>2.1)return null;
        Rect outer=new Rect((int)(w*.936),(int)(h*.008),(int)(w*.976),(int)(h*.092));
        Rect inner=new Rect((int)(w*.947),(int)(h*.027),(int)(w*.965),(int)(h*.068));
        int gold=0,total=0,blue=0,n=0;
        for(int y=outer.top;y<outer.bottom;y++)for(int x=outer.left;x<outer.right;x++){
            int p=bitmap.getPixel(x,y),r=(p>>16)&255,g=(p>>8)&255,b=p&255;
            if(r>150 && g>95 && b<140 && r>g*.95)gold++;total++;
        }
        for(int y=inner.top;y<inner.bottom;y++)for(int x=inner.left;x<inner.right;x++){
            int p=bitmap.getPixel(x,y),r=(p>>16)&255,g=(p>>8)&255,b=p&255;
            if(b>35 && b>r*1.15 && b>g*1.05)blue++;n++;
        }
        return total>0 && n>0 && gold/(double)total>.12 && blue/(double)n<.05?inner:null;
    }
}
