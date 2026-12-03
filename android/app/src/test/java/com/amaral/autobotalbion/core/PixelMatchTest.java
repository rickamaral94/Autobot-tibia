package com.amaral.autobotalbion.core;
import org.junit.Test;
import static org.junit.Assert.*;
public final class PixelMatchTest {
    @Test public void changedTargetIsRejected(){int[] before=new int[100],after=new int[100];java.util.Arrays.fill(before,0xff101010);java.util.Arrays.fill(after,0xff101010);for(int i=30;i<50;i++)after[i]=0xffffffff;assertFalse(PixelMatch.same(before,after));}
    @Test public void minorRenderingNoiseDoesNotInvalidateStableTarget(){int[] before=new int[100],after=new int[100];java.util.Arrays.fill(before,0xff101010);java.util.Arrays.fill(after,0xff121212);assertTrue(PixelMatch.same(before,after));after[0]=0xffffffff;after[1]=0xffffffff;assertFalse(PixelMatch.same(before,after));}
    @Test public void missingOrIncompatibleEvidenceIsRejected(){assertFalse(PixelMatch.same(null,new int[1]));assertFalse(PixelMatch.same(new int[0],new int[0]));assertFalse(PixelMatch.same(new int[2],new int[1]));}
}
