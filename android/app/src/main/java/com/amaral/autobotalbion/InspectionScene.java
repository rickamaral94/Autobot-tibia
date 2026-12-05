package com.amaral.autobotalbion;
import android.graphics.*;
/** Synthetic debug fixture; contains no client assets or user screenshots. */
public final class InspectionScene {
    private InspectionScene() {}
    public static RectF button(float w,float h){return new RectF(w*.891f,h*.036f,w*.935f,h*.114f);}
    public static void draw(Canvas c,int width,int height,boolean opened){
        c.save();c.scale(width/1280f,height/720f);c.drawColor(Color.rgb(22,45,30));Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);p.setTypeface(Typeface.create(Typeface.SANS_SERIF,Typeface.BOLD));
        p.setColor(Color.rgb(206,69,53));c.drawRect(95,40,280,70,p);p.setColor(Color.rgb(40,121,200));c.drawRect(95,72,280,96,p);
        p.setColor(Color.WHITE);p.setTextSize(20);c.drawText("2227/2227",120,63,p);p.setTextSize(18);c.drawText("241/241",125,92,p);
        if(!opened){
            p.setTextSize(26);c.drawText("ÁREA DE TESTE",850,42,p);
            p.setColor(Color.rgb(238,190,30));c.drawCircle(1169,54,27,p);p.setColor(Color.rgb(125,37,32));c.drawCircle(1169,54,21,p);p.setColor(Color.rgb(255,232,162));c.drawRect(1162,47,1176,61,p);
            // A second circular control is present but lies outside the marked point.
            p.setColor(Color.rgb(238,190,30));c.drawCircle(1235,36,22,p);
            p.setColor(Color.rgb(92,32,23));c.drawCircle(1235,36,16,p);
            p.setColor(Color.YELLOW);c.drawCircle(1235,36,6,p);
            p.setColor(Color.WHITE);p.setTextSize(26);c.drawText("SYNTHETIC INVENTORY INSPECTION",350,350,p);
        }else{
            p.setColor(Color.rgb(227,193,147));c.drawRect(850,0,1275,720,p);p.setColor(Color.BLACK);p.setTextSize(32);c.drawText("Inventário",950,70,p);
            p.setTextSize(26);c.drawText("7% (243%)",1000,415,p);p.setTextSize(21);c.drawText("Classificar",1010,665,p);c.drawText("Empilhar",1150,665,p);
            p.setTextSize(17);c.drawText("Valor est. de Mercado: 64000",970,705,p);
            p.setColor(Color.BLUE);c.drawCircle(1224,34,22,p);p.setColor(Color.YELLOW);p.setTextSize(28);c.drawText("X",1214,44,p);
        }
        c.restore();
    }
}
