package com.amaral.autobotalbion.core;

/** Compara a região reconhecida, tolerando apenas ruído pequeno de renderização. */
public final class PixelMatch {
    private PixelMatch() {}
    public static boolean same(int[] expected,int[] actual){
        if(expected==null || actual==null || expected.length==0 || expected.length!=actual.length)return false;
        int changed=0,limit=expected.length/100;
        for(int i=0;i<expected.length;i++){
            int a=expected[i],b=actual[i];
            if(Math.abs(((a>>16)&255)-((b>>16)&255))>16 || Math.abs(((a>>8)&255)-((b>>8)&255))>16 || Math.abs((a&255)-(b&255))>16){if(++changed>limit)return false;}
        }
        return true;
    }
}
