package com.amaral.autobotalbion;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.Bundle;
import android.view.MotionEvent;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import com.amaral.autobotalbion.core.InventoryCalibration;

public final class InventoryCalibrationActivity extends Activity {
    private Bitmap image;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Session session = Session.INSTANCE;
        if (!session.active && !session.diagnostic && session.report != null) {
            image = session.report.closedInventoryPreview();
        }
        if (image == null) {
            Toast.makeText(this, "Use Observar Albion com a mochila fechada. Depois pare a captura e volte aqui.",
                    Toast.LENGTH_LONG).show();
            finish();
            return;
        }

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        TextView instructions = new TextView(this);
        instructions.setText("Toque no centro do botão que abre o inventário no seu HUD. Confira a marca antes de salvar.");
        instructions.setPadding(16, 8, 16, 8);
        content.addView(instructions);
        Button save = new Button(this);
        save.setText("Salvar botão marcado");
        save.setAllCaps(false);
        save.setEnabled(false);
        Preview preview = new Preview(save, instructions);
        content.addView(preview, new LinearLayout.LayoutParams(-1, 0, 1));
        content.addView(save);
        save.setOnClickListener(view -> {
            if (preview.calibration == null) return;
            if (InventoryCalibrationStore.save(this, preview.calibration)) {
                Toast.makeText(this, "Botão salvo para este layout.", Toast.LENGTH_SHORT).show();
                finish();
            } else {
                Toast.makeText(this, "Não foi possível salvar o botão.", Toast.LENGTH_LONG).show();
            }
        });
        setContentView(content);
    }

    @Override protected void onDestroy() {
        if (image != null) image.recycle();
        super.onDestroy();
    }

    private final class Preview extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
        private final RectF area = new RectF();
        private final Button save;
        private final TextView instructions;
        private InventoryCalibration calibration;
        private int markedX, markedY;

        Preview(Button save, TextView instructions) {
            super(InventoryCalibrationActivity.this);
            this.save = save;
            this.instructions = instructions;
            setContentDescription("Captura do Albion para marcar o botão do inventário");
            setClickable(true);
        }

        @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
            if (w <= 0 || h <= 0) return;
            float scale = Math.min((float) w / image.getWidth(), (float) h / image.getHeight());
            float left = (w - image.getWidth() * scale) / 2;
            float top = (h - image.getHeight() * scale) / 2;
            area.set(left, top, w - left, h - top);
        }

        @Override protected void onDraw(Canvas canvas) {
            canvas.drawBitmap(image, null, area, paint);
            if (calibration == null) return;
            float x = area.left + area.width() * markedX / image.getWidth();
            float y = area.top + area.height() * markedY / image.getHeight();
            paint.setColor(Color.CYAN);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(3);
            canvas.drawCircle(x, y, 14, paint);
            paint.setStyle(Paint.Style.FILL);
        }

        @Override public boolean onTouchEvent(MotionEvent event) {
            if (event.getAction() != MotionEvent.ACTION_UP) return true;
            if (area.contains(event.getX(), event.getY())) {
                markedX = (int) ((event.getX() - area.left) * image.getWidth() / area.width());
                markedY = (int) ((event.getY() - area.top) * image.getHeight() / area.height());
                calibration = InventoryCalibration.mark(image.getWidth(), image.getHeight(),
                        markedX, markedY, image::getPixel);
                save.setEnabled(calibration != null);
                instructions.setText(calibration == null
                        ? "O recorte ficou sem contraste ou perto da borda. Toque no centro do ícone."
                        : "Confira a marca no botão que você usa para abrir o inventário e salve.");
                invalidate();
                performClick();
            }
            return true;
        }

        @Override public boolean performClick() {
            super.performClick();
            return true;
        }
    }
}
