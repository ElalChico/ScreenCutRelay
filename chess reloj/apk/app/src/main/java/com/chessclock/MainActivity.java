package com.chessclock;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.util.Log;
import android.util.TypedValue;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import androidx.appcompat.app.AppCompatActivity;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.session.MediaSession;
import android.media.ToneGenerator;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.inputmethod.EditorInfo;
import android.content.res.Configuration;
import java.util.concurrent.atomic.AtomicReference;

public class MainActivity extends AppCompatActivity {

    private static final String STATE_IDLE = "idle";
    private static final String STATE_P1 = "p1";
    private static final String STATE_P2 = "p2";
    
    private static final int[][] THEME_GRADIENTS = {
        {0xFF00C853, 0xFF69F0AE}, // Verde
        {0xFF1976D2, 0xFF64B5F6}, // Azul
        {0xFFD32F2F, 0xFFE57373}, // Rojo
        {0xFF7B1FA2, 0xFFBA68C8}, // Morado
        {0xFFF57C00, 0xFFFFA726}, // Naranja
    };
    private static final int INACTIVE_BG = 0xFF1F1F1F;
    private int currentTheme = 0;
    private boolean player1IsLeft = true;

    private TextView tvTime1, tvTime2, tvLabel1, tvLabel2, tvBadge1, tvBadge2;
    private LinearLayout gameArea;
    private View panel1, panel2;
    private FrameLayout setupOverlay, gameOverModal;
    private View configBtn;
    private longPressRingView longPressView;
    private float longPressX = 0, longPressY = 0;
    private AtomicReference<String> timeData = new AtomicReference<>("{\"p1\":\"10:00\",\"p2\":\"10:00\",\"active\":\"idle\",\"total\":\"10:00\"}");
    private TimeServer timeServer;
    private ClockSender clockSender;
    private EditText etPcIp;
    private TextView tvConnectionStatus;

    private int initialSeconds = 600;
    private int increment = 0;
    private int time1 = 600, time2 = 600;
    private String state = STATE_IDLE;
    private boolean gameInProgress = false;
    private boolean gamePaused = false;
    private View pauseBtn;

    private final Handler timerHandler = new Handler(Looper.getMainLooper());
    private Runnable timerRunnable;

    private MediaSession mediaSession;
    private AudioManager audioManager;
    private AudioFocusRequest audioFocusRequest;
    private TextView tvLoser;

    private final BroadcastReceiver mediaButtonReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            int keyCode = intent.getIntExtra("keyCode", -1);
            if (keyCode == KeyEvent.KEYCODE_HEADSETHOOK ||
                keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE ||
                keyCode == KeyEvent.KEYCODE_MEDIA_STOP ||
                keyCode == KeyEvent.KEYCODE_MEDIA_NEXT ||
                keyCode == KeyEvent.KEYCODE_MEDIA_PREVIOUS ||
                keyCode == KeyEvent.KEYCODE_ASSIST) {
                processMove();
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN
                | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        
        // Prevent Google Assistant from reacting to long presses
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE,
                             WindowManager.LayoutParams.FLAG_SECURE);

        audioManager = (AudioManager) getSystemService(AUDIO_SERVICE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#0d0d0d"));
        setContentView(root);
        
        // Create visual feedback for long press
        longPressView = new longPressRingView(this);
        root.addView(longPressView, new FrameLayout.LayoutParams(-1, -1));

        // Config button (top-right corner)
        configBtn = createConfigButton();
        FrameLayout.LayoutParams configLp = new FrameLayout.LayoutParams(dpToPx(48), dpToPx(48));
        configLp.gravity = Gravity.TOP | Gravity.END;
        configLp.setMargins(0, dpToPx(16), dpToPx(16), 0);
        configBtn.setLayoutParams(configLp);
        configBtn.setVisibility(View.GONE);
        root.addView(configBtn);

        // Pause button (top-right, left of config)
        pauseBtn = createPauseButton();
        FrameLayout.LayoutParams pauseLp = new FrameLayout.LayoutParams(dpToPx(48), dpToPx(48));
        pauseLp.gravity = Gravity.TOP | Gravity.END;
        pauseLp.setMargins(0, dpToPx(16), dpToPx(68), 0);
        pauseBtn.setLayoutParams(pauseLp);
        pauseBtn.setVisibility(View.GONE);
        root.addView(pauseBtn);

        gameArea = new LinearLayout(this);
        gameArea.setLayoutParams(new FrameLayout.LayoutParams(-1, -1));
        gameArea.setOrientation(LinearLayout.HORIZONTAL);
        root.addView(gameArea);

        // Setup long press -> Home with progress ring
        final Runnable homeRunnable = new Runnable() {
            @Override public void run() {
                Intent home = new Intent(Intent.ACTION_MAIN);
                home.addCategory(Intent.CATEGORY_HOME);
                startActivity(home);
                resetLongPress();
            }
        };
        
        final int DELAY_MS = 5000;
        final Handler longPressHandler = new Handler(Looper.getMainLooper());
        
        gameArea.setOnTouchListener((v, event) -> {
            switch (event.getAction()) {
                case MotionEvent.ACTION_DOWN:
                    longPressX = event.getX();
                    longPressY = event.getY();
                    longPressView.setPosition(longPressX, longPressY);
                    longPressView.setVisibility(View.VISIBLE);
                    longPressView.startProgress();
                    longPressHandler.postDelayed(homeRunnable, DELAY_MS);
                    break;
                case MotionEvent.ACTION_MOVE:
                    // If finger moves too much, cancel
                    float dx = Math.abs(event.getX() - longPressX);
                    float dy = Math.abs(event.getY() - longPressY);
                    if (dx > 50 || dy > 50) {
                        longPressHandler.removeCallbacks(homeRunnable);
                    }
                    break;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    longPressHandler.removeCallbacks(homeRunnable);
                    resetLongPress();
                    break;
            }
            return true;
        });
        
        panel1 = createPlayerPanel(gameArea, "Jugador 1", true);
        panel2 = createPlayerPanel(gameArea, "Jugador 2", false);
        
        setupOverlay = createSetupOverlay(root);
        root.addView(setupOverlay);
        
        gameOverModal = createGameOverModal(root);
        root.addView(gameOverModal);
        
        setupMediaSession();
        requestAudioFocus();
        registerReceiver(mediaButtonReceiver, new IntentFilter("com.chessclock.MEDIA_BUTTON"));

        timeServer = new TimeServer(8080, timeData);
        timeServer.start();

        clockSender = new ClockSender(timeData);
        clockSender.setOnStatusListener((status, connected) -> runOnUiThread(() -> {
            if (tvConnectionStatus != null) {
                tvConnectionStatus.setText(status);
                tvConnectionStatus.setTextColor(Color.parseColor(connected ? "#00C853" : "#ff5555"));
            }
        }));

        // Restore saved IP only
        SharedPreferences prefs = getSharedPreferences("chessclock", MODE_PRIVATE);
        String savedIp = prefs.getString("pcIp", "");
        if (!savedIp.isEmpty() && etPcIp != null) {
            etPcIp.setText(savedIp);
        }
    }
    
    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);

        if (newConfig.orientation == Configuration.ORIENTATION_LANDSCAPE) {
            getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
    }
    
    private void resetLongPress() {
        longPressView.setVisibility(View.INVISIBLE);
        longPressView.resetProgress(); 
    }
    
    private class longPressRingView extends View {
        private Paint ringPaint;
        private float radius = 0;
        private float progress = 0;
        private float centerX, centerY;
        
        public longPressRingView(Context context) {
            super(context);
            ringPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
            ringPaint.setStyle(Paint.Style.STROKE);
            ringPaint.setColor(Color.WHITE);
            ringPaint.setStrokeWidth(8);
            radius = dpToPx(60);
            setVisibility(View.INVISIBLE);
        }
        
        void setPosition(float x, float y) {
            centerX = x;
            centerY = y;
            invalidate();
        }
        
        void startProgress() {
            progress = 0;
            invalidate();
        }
        
        void resetProgress() {
            progress = 0;
            invalidate();
        }
        
        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            if (progress > 0 && centerX > 0 && centerY > 0) {
                float sweepAngle = 3.6f * (progress * 100);
                ringPaint.setAlpha((int)(255 * (0.5f + 0.5f * progress)));
                canvas.drawCircle(centerX, centerY, radius, ringPaint);
                ringPaint.setAlpha(255);
                canvas.drawArc(centerX - radius, centerY - radius, 
                              centerX + radius, centerY + radius,
                              -90, sweepAngle, false, ringPaint);
            }
        }
    }

    private View createConfigButton() {
        Button btn = new Button(this);
        btn.setText("☰");
        btn.setTextSize(22);
        btn.setTextColor(Color.parseColor("#aaaaaa"));
        btn.setAllCaps(false);
        btn.setGravity(Gravity.CENTER);
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(Color.parseColor("#2a2a2a"));
        btn.setBackground(bg);
        btn.setOnClickListener(v -> {
            stopTimer();
            gamePaused = false;
            if (clockSender != null) clockSender.stop();
            state = STATE_IDLE;
            gameInProgress = false;
            updateVisuals();
            getSharedPreferences("chessclock", MODE_PRIVATE).edit()
                .putBoolean("gameStarted", false).apply();
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
            setupOverlay.setVisibility(View.VISIBLE);
            configBtn.setVisibility(View.GONE);
            pauseBtn.setVisibility(View.GONE);
        });
        return btn;
    }

    private View createPauseButton() {
        Button btn = new Button(this);
        btn.setText("❚❚");
        btn.setTextSize(18);
        btn.setTextColor(Color.parseColor("#aaaaaa"));
        btn.setAllCaps(false);
        btn.setGravity(Gravity.CENTER);
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(Color.parseColor("#2a2a2a"));
        btn.setBackground(bg);
        btn.setOnClickListener(v -> {
            if (!gameInProgress) return;
            gamePaused = !gamePaused;
            if (gamePaused) {
                stopTimer();
                btn.setText("▶");
                btn.setTextColor(Color.parseColor("#00C853"));
            } else {
                if (!state.equals(STATE_IDLE)) {
                    startTimer();
                }
                btn.setText("❚❚");
                btn.setTextColor(Color.parseColor("#aaaaaa"));
            }
            updateDisplay();
        });
        return btn;
    }

    private View createPlayerPanel(LinearLayout parent, String label, boolean isFirst) {
        LinearLayout panel = new LinearLayout(this);
        panel.setLayoutParams(new LinearLayout.LayoutParams(0, -1, 1f));
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        panel.setBackgroundColor(INACTIVE_BG);
        panel.setPadding(dpToPx(20), dpToPx(20), dpToPx(20), dpToPx(20));
        parent.addView(panel);

        int screenH = getResources().getDisplayMetrics().heightPixels;
        int screenW = getResources().getDisplayMetrics().widthPixels;

        TextView badge = new TextView(this);
        badge.setId(View.generateViewId());
        badge.setText("+0s");
        badge.setTextColor(Color.parseColor("#333333"));
        badge.setTextSize(18);
        badge.setTypeface(Typeface.MONOSPACE);
        badge.setGravity(Gravity.END | Gravity.TOP);
        badge.setPadding(0, dpToPx(10), dpToPx(15), 0);
        panel.addView(badge, new LinearLayout.LayoutParams(-1, -2));
        if (isFirst) tvBadge1 = badge; else tvBadge2 = badge;

        TextView lbl = new TextView(this);
        lbl.setText(label);
        lbl.setTextColor(Color.parseColor("#444444"));
        lbl.setTextSize(22);
        lbl.setGravity(Gravity.CENTER);
        lbl.setLetterSpacing(0.15f);
        panel.addView(lbl, new LinearLayout.LayoutParams(-1, -2));

        TextView time = new TextView(this);
        time.setText("10:00");
        time.setTextColor(Color.parseColor("#555555"));
        float timeSizePx = Math.min(screenW * 0.15f, screenH * 0.26f);
        time.setTextSize(TypedValue.COMPLEX_UNIT_PX, timeSizePx);
        time.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        time.setGravity(Gravity.CENTER);
        time.setIncludeFontPadding(false);
        panel.addView(time, new LinearLayout.LayoutParams(-1, -1));
        if (isFirst) tvTime1 = time; else tvTime2 = time;

        if (isFirst) {
            tvLabel1 = lbl;
            panel1 = panel;
        } else {
            tvLabel2 = lbl;
            panel2 = panel;
        }

        panel.setOnClickListener(v -> processMove());
        return panel;
    }
    
    private FrameLayout createGameOverModal(FrameLayout root) {
        FrameLayout modal = new FrameLayout(this);
        modal.setLayoutParams(new FrameLayout.LayoutParams(-1, -1));
        modal.setBackgroundColor(Color.parseColor("#D0000000"));
        modal.setVisibility(View.GONE);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER);
        card.setBackgroundColor(Color.parseColor("#1a1a1a"));
        card.setPadding(dpToPx(60), dpToPx(50), dpToPx(60), dpToPx(50));
        {
            FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(-2, -2);
            lp.gravity = Gravity.CENTER;
            card.setLayoutParams(lp);
        }
        modal.addView(card);

        TextView title = new TextView(this);
        title.setText("Tiempo Agotado");
        title.setTextColor(Color.parseColor("#ff3333"));
        title.setTextSize(28);
        title.setGravity(Gravity.CENTER);
        card.addView(title);

        tvLoser = new TextView(this);
        tvLoser.setText("Jugador 1");
        tvLoser.setTextColor(Color.WHITE);
        tvLoser.setTextSize(22);
        tvLoser.setGravity(Gravity.CENTER);
        tvLoser.setPadding(0, dpToPx(15), 0, dpToPx(30));
        card.addView(tvLoser);

        // Nueva Partida button
        Button nuevaPartidaBtn = new Button(this);
        nuevaPartidaBtn.setText("NUEVA PARTIDA");
        nuevaPartidaBtn.setTextColor(Color.WHITE);
        nuevaPartidaBtn.setBackgroundColor(Color.TRANSPARENT);
        nuevaPartidaBtn.setPadding(dpToPx(40), dpToPx(15), dpToPx(40), dpToPx(15));
        nuevaPartidaBtn.setTextSize(18);
        nuevaPartidaBtn.setAllCaps(true);
        nuevaPartidaBtn.setOnClickListener(v -> {
            modal.setVisibility(View.GONE);
            gameInProgress = false;
            gamePaused = false;
            getSharedPreferences("chessclock", MODE_PRIVATE).edit()
                .putBoolean("gameStarted", false).apply();
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
            setupOverlay.setVisibility(View.VISIBLE);
            resetGame();
            stopService(new Intent(this, ClockMediaService.class));
        });
        card.addView(nuevaPartidaBtn);

        // Volver a Configurar button
        Button volverConfigBtn = new Button(this);
        volverConfigBtn.setText("VOLVER A CONFIGURAR");
        volverConfigBtn.setTextColor(Color.parseColor("#ff9900"));
        volverConfigBtn.setBackgroundColor(Color.TRANSPARENT);
        volverConfigBtn.setPadding(dpToPx(20), dpToPx(10), dpToPx(20), dpToPx(10));
        volverConfigBtn.setTextSize(16);
        volverConfigBtn.setAllCaps(false);
        volverConfigBtn.setOnClickListener(v -> {
            modal.setVisibility(View.GONE);
            gameInProgress = false;
            gamePaused = false;
            getSharedPreferences("chessclock", MODE_PRIVATE).edit()
                .putBoolean("gameStarted", false).apply();
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
            setupOverlay.setVisibility(View.VISIBLE);
            stopService(new Intent(this, ClockMediaService.class));
        });
        card.addView(volverConfigBtn);

        return modal;
    }
    
    private FrameLayout createSetupOverlay(FrameLayout root) {
        // Colors
        final int BG = Color.parseColor("#0d0d0d");
        final int CARD_BG = Color.parseColor("#161616");
        final int SECTION_BG = Color.parseColor("#1c1c1c");
        final int ACCENT = Color.parseColor("#00C853");
        final int ACCENT2 = Color.parseColor("#2979FF");
        final int TEXT_WHITE = Color.WHITE;
        final int TEXT_DIM = Color.parseColor("#999999");
        final int TEXT_MUTED = Color.parseColor("#666666");
        final int BORDER = Color.parseColor("#2a2a2a");
        final int INPUT_BG = Color.parseColor("#111111");

        FrameLayout overlay = new FrameLayout(this);
        overlay.setLayoutParams(new FrameLayout.LayoutParams(-1, -1));
        overlay.setBackgroundColor(BG);

        LinearLayout wrapper = new LinearLayout(this);
        wrapper.setOrientation(LinearLayout.VERTICAL);
        wrapper.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams wrapLp = new FrameLayout.LayoutParams(-2, -2);
        wrapLp.gravity = Gravity.CENTER;
        wrapper.setLayoutParams(wrapLp);
        overlay.addView(wrapper);

        ScrollView scroll = new ScrollView(this);
        scroll.setLayoutParams(new LinearLayout.LayoutParams(-1, -1));
        scroll.setFillViewport(true);
        wrapper.addView(scroll);

        // Outer card
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        card.setBackgroundColor(CARD_BG);
        card.setPadding(dpToPx(32), dpToPx(28), dpToPx(32), dpToPx(16));
        GradientDrawable cardBg = new GradientDrawable();
        cardBg.setColor(CARD_BG);
        cardBg.setCornerRadius(dpToPx(16));
        cardBg.setStroke(1, BORDER);
        card.setBackground(cardBg);
        scroll.addView(card);

        // === HEADER ===
        TextView icon = new TextView(this);
        icon.setText("\u265E");
        icon.setTextSize(36);
        icon.setTextColor(ACCENT);
        icon.setGravity(Gravity.CENTER);
        icon.setPadding(0, 0, 0, dpToPx(4));
        card.addView(icon);

        TextView title = new TextView(this);
        title.setText("RELOJ DE AJEDREZ");
        title.setTextColor(TEXT_WHITE);
        title.setTextSize(20);
        title.setLetterSpacing(0.15f);
        title.setGravity(Gravity.CENTER);
        title.setPadding(0, 0, 0, dpToPx(4));
        card.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("Configura la partida");
        subtitle.setTextColor(TEXT_MUTED);
        subtitle.setTextSize(13);
        subtitle.setGravity(Gravity.CENTER);
        subtitle.setPadding(0, 0, 0, dpToPx(20));
        card.addView(subtitle);

        // === SECTION: TIEMPO ===
        card.addView(createSectionLabel("TIEMPO DE PARTIDA", TEXT_DIM));

        // Preset buttons
        int[] presetMinutes = {10, 15, 20, 30, 40, 60};
        LinearLayout presetRow = new LinearLayout(this);
        presetRow.setOrientation(LinearLayout.HORIZONTAL);
        presetRow.setGravity(Gravity.CENTER);
        presetRow.setPadding(dpToPx(4), 0, dpToPx(4), 0);
        card.addView(presetRow);

        final int[] selectedPreset = {10};
        final boolean[] useCustom = {false};
        final Button[] presetBtns = new Button[presetMinutes.length];
        final LinearLayout[] customRowRef = new LinearLayout[1];
        final TextView[] customLabelRef = new TextView[1];
        int btnMargin = dpToPx(3);

        for (int i = 0; i < presetMinutes.length; i++) {
            final int min = presetMinutes[i];
            Button pb = new Button(this);
            pb.setText(min + "m");
            pb.setTextSize(13);
            pb.setAllCaps(true);
            LinearLayout.LayoutParams pbLp = new LinearLayout.LayoutParams(0, -2, 1f);
            pbLp.setMargins(btnMargin, 0, btnMargin, 0);
            pb.setLayoutParams(pbLp);
            pb.setPadding(dpToPx(6), dpToPx(10), dpToPx(6), dpToPx(10));

            boolean isSelected = (min == 10);
            stylePresetBtn(pb, isSelected, ACCENT);

            pb.setOnClickListener(v -> {
                selectedPreset[0] = min;
                useCustom[0] = false;
                if (customRowRef[0] != null) customRowRef[0].setVisibility(View.GONE);
                for (Button b : presetBtns) stylePresetBtn(b, false, ACCENT);
                stylePresetBtn(pb, true, ACCENT);
                if (customLabelRef[0] != null) updateCustomLabel(customLabelRef[0], false, ACCENT2);
            });
            presetBtns[i] = pb;
            presetRow.addView(pb);
        }

        // Custom toggle
        LinearLayout customToggle = new LinearLayout(this);
        customToggle.setOrientation(LinearLayout.HORIZONTAL);
        customToggle.setGravity(Gravity.CENTER);
        customToggle.setPadding(0, dpToPx(10), 0, dpToPx(6));
        card.addView(customToggle);

        TextView customToggleLabel = new TextView(this);
        customToggleLabel.setText("Personalizar tiempo");
        customToggleLabel.setTextColor(TEXT_MUTED);
        customToggleLabel.setTextSize(13);
        customToggle.addView(customToggleLabel);
        customLabelRef[0] = customToggleLabel;

        TextView customArrow = new TextView(this);
        customArrow.setText("  \u25BC");
        customArrow.setTextColor(TEXT_MUTED);
        customArrow.setTextSize(10);
        customToggle.addView(customArrow);

        // Custom row (hidden)
        LinearLayout customRow = new LinearLayout(this);
        customRow.setOrientation(LinearLayout.HORIZONTAL);
        customRow.setGravity(Gravity.CENTER);
        customRow.setVisibility(View.GONE);
        customRow.setPadding(dpToPx(8), dpToPx(4), dpToPx(8), 0);
        GradientDrawable customBg = new GradientDrawable();
        customBg.setColor(SECTION_BG);
        customBg.setCornerRadius(dpToPx(10));
        customBg.setStroke(1, BORDER);
        customRow.setBackground(customBg);
        customRow.setPadding(dpToPx(12), dpToPx(8), dpToPx(12), dpToPx(8));
        card.addView(customRow);
        customRowRef[0] = customRow;

        // Minutes picker
        LinearLayout minGroup = new LinearLayout(this);
        minGroup.setOrientation(LinearLayout.VERTICAL);
        minGroup.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams minLp = new LinearLayout.LayoutParams(0, -2, 1f);
        minGroup.setLayoutParams(minLp);
        minGroup.addView(createSmallLabel("MINUTOS", TEXT_MUTED));

        android.widget.NumberPicker npMin = new android.widget.NumberPicker(this);
        npMin.setMinValue(0);
        npMin.setMaxValue(180);
        npMin.setValue(10);
        npMin.setWrapSelectorWheel(false);
        npMin.setTextColor(TEXT_WHITE);
        npMin.setTextSize(18);
        minGroup.addView(npMin);
        customRow.addView(minGroup);

        // Seconds picker
        LinearLayout secGroup = new LinearLayout(this);
        secGroup.setOrientation(LinearLayout.VERTICAL);
        secGroup.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams secLp = new LinearLayout.LayoutParams(0, -2, 1f);
        secGroup.setLayoutParams(secLp);
        secGroup.addView(createSmallLabel("SEGUNDOS", TEXT_MUTED));

        android.widget.NumberPicker npSec = new android.widget.NumberPicker(this);
        npSec.setMinValue(0);
        npSec.setMaxValue(59);
        npSec.setValue(0);
        npSec.setWrapSelectorWheel(true);
        npSec.setTextColor(TEXT_WHITE);
        npSec.setTextSize(18);
        secGroup.addView(npSec);
        customRow.addView(secGroup);

        customToggle.setOnClickListener(v -> {
            useCustom[0] = !useCustom[0];
            if (useCustom[0]) {
                customRow.setVisibility(View.VISIBLE);
                npMin.setValue(selectedPreset[0]);
                npSec.setValue(0);
                for (Button b : presetBtns) stylePresetBtn(b, false, ACCENT);
                updateCustomLabel(customToggleLabel, true, ACCENT2);
            } else {
                customRow.setVisibility(View.GONE);
                for (int i = 0; i < presetMinutes.length; i++) {
                    stylePresetBtn(presetBtns[i], presetMinutes[i] == selectedPreset[0], ACCENT);
                }
                updateCustomLabel(customToggleLabel, false, ACCENT2);
            }
        });

        // === SECTION: INCREMENTO ===
        card.addView(createSectionLabel("INCREMENTO", TEXT_DIM));
        LinearLayout incRow = new LinearLayout(this);
        incRow.setOrientation(LinearLayout.HORIZONTAL);
        incRow.setGravity(Gravity.CENTER);
        GradientDrawable incBg = new GradientDrawable();
        incBg.setColor(SECTION_BG);
        incBg.setCornerRadius(dpToPx(10));
        incBg.setStroke(1, BORDER);
        incRow.setBackground(incBg);
        incRow.setPadding(dpToPx(12), dpToPx(4), dpToPx(12), dpToPx(4));
        LinearLayout.LayoutParams incLp = new LinearLayout.LayoutParams(-1, -2);
        incLp.setMargins(dpToPx(8), 0, dpToPx(8), dpToPx(4));
        incRow.setLayoutParams(incLp);
        incRow.addView(createSmallLabel("SEGUNDOS  ", TEXT_MUTED));

        android.widget.NumberPicker npInc = new android.widget.NumberPicker(this);
        npInc.setMinValue(0);
        npInc.setMaxValue(60);
        npInc.setValue(0);
        npInc.setWrapSelectorWheel(false);
        npInc.setTextColor(TEXT_WHITE);
        npInc.setTextSize(18);
        incRow.addView(npInc);
        card.addView(incRow);

        // === SECTION: RED ===
        card.addView(createSectionLabel("CONEXION PC (OPCIONAL)", TEXT_DIM));
        etPcIp = new EditText(this);
        etPcIp.setHint("IP de la PC (192.x.x.x)");
        etPcIp.setHintTextColor(TEXT_MUTED);
        etPcIp.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        etPcIp.setFocusable(true);
        etPcIp.setFocusableInTouchMode(true);
        etPcIp.setTextColor(TEXT_WHITE);
        etPcIp.setTextSize(15);
        etPcIp.setGravity(Gravity.CENTER);
        etPcIp.setImeOptions(EditorInfo.IME_ACTION_DONE);
        GradientDrawable inputBg = new GradientDrawable();
        inputBg.setColor(INPUT_BG);
        inputBg.setCornerRadius(dpToPx(8));
        inputBg.setStroke(1, BORDER);
        etPcIp.setBackground(inputBg);
        etPcIp.setPadding(dpToPx(16), dpToPx(12), dpToPx(16), dpToPx(12));
        LinearLayout.LayoutParams etLp = new LinearLayout.LayoutParams(-1, -2);
        etLp.setMargins(dpToPx(8), 0, dpToPx(8), dpToPx(4));
        etPcIp.setLayoutParams(etLp);
        String savedIp = getSharedPreferences("chessclock", MODE_PRIVATE).getString("pcIp", "");
        if (!savedIp.isEmpty()) etPcIp.setText(savedIp);
        card.addView(etPcIp);

        // Connection status
        tvConnectionStatus = new TextView(this);
        tvConnectionStatus.setText("");
        tvConnectionStatus.setTextColor(TEXT_MUTED);
        tvConnectionStatus.setTextSize(12);
        tvConnectionStatus.setGravity(Gravity.CENTER);
        tvConnectionStatus.setPadding(0, dpToPx(4), 0, 0);
        card.addView(tvConnectionStatus);

        // === START BUTTON ===
        Button btn = new Button(this);
        btn.setText("INICIAR PARTIDA");
        btn.setTextColor(Color.BLACK);
        btn.setTextSize(16);
        btn.setAllCaps(true);
        btn.setLetterSpacing(0.1f);
        GradientDrawable startBg = new GradientDrawable();
        startBg.setOrientation(GradientDrawable.Orientation.LEFT_RIGHT);
        startBg.setColors(new int[]{ACCENT, Color.parseColor("#00E676")});
        startBg.setCornerRadius(dpToPx(10));
        btn.setBackground(startBg);
        btn.setPadding(dpToPx(40), dpToPx(16), dpToPx(40), dpToPx(16));
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(-1, -2);
        btnLp.setMargins(dpToPx(8), dpToPx(12), dpToPx(8), dpToPx(8));
        btn.setLayoutParams(btnLp);
        btn.setOnClickListener(v -> {
            if (useCustom[0]) {
                initialSeconds = Math.max(1, npMin.getValue() * 60 + npSec.getValue());
            } else {
                initialSeconds = selectedPreset[0] * 60;
            }
            increment = npInc.getValue();
            time1 = initialSeconds;
            time2 = initialSeconds;
            gamePaused = false;
            tvBadge1.setText("+" + increment + "s");
            tvBadge2.setText("+" + increment + "s");

            if (!player1IsLeft) {
                gameArea.removeAllViews();
                gameArea.addView(panel2);
                gameArea.addView(panel1);
            } else {
                gameArea.removeAllViews();
                gameArea.addView(panel1);
                gameArea.addView(panel2);
            }

            state = STATE_IDLE;
            gameInProgress = true;
            updateDisplay();
            updateVisuals();
            overlay.setVisibility(View.GONE);
            startService(new Intent(this, ClockMediaService.class));

            String pcIp = etPcIp.getText().toString().trim();
            if (!pcIp.isEmpty()) {
                tvConnectionStatus.setText("Conectando a " + pcIp + "...");
                tvConnectionStatus.setTextColor(Color.parseColor("#FFC107"));
                clockSender.setPcIp(pcIp);
                clockSender.start();
            } else {
                tvConnectionStatus.setText("Modo standalone");
                tvConnectionStatus.setTextColor(TEXT_MUTED);
            }
            getSharedPreferences("chessclock", MODE_PRIVATE).edit()
                .putBoolean("gameStarted", true)
                .putInt("initialSeconds", initialSeconds)
                .putInt("increment", increment)
                .putString("pcIp", pcIp)
                .commit();
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);
        });
        card.addView(btn);

        // === SECTION: TEMA ===
        card.addView(createSectionLabel("TEMA", TEXT_DIM));
        LinearLayout themeRow = new LinearLayout(this);
        themeRow.setOrientation(LinearLayout.HORIZONTAL);
        themeRow.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams themeRowLp = new LinearLayout.LayoutParams(-1, -2);
        themeRowLp.setMargins(dpToPx(8), 0, dpToPx(8), dpToPx(4));
        themeRow.setLayoutParams(themeRowLp);
        card.addView(themeRow);

        int themeCircleSize = dpToPx(30);
        int themeCircleMargin = dpToPx(6);
        for (int i = 0; i < THEME_GRADIENTS.length; i++) {
            final int index = i;
            View circle = new View(this);
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(themeCircleSize, themeCircleSize);
            clp.setMargins(themeCircleMargin / 2, 0, themeCircleMargin / 2, 0);
            circle.setLayoutParams(clp);

            GradientDrawable gd = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                    new int[]{THEME_GRADIENTS[i][0], THEME_GRADIENTS[i][1]});
            gd.setShape(GradientDrawable.OVAL);
            gd.setStroke(2, BORDER);
            circle.setBackground(gd);

            circle.setOnClickListener(v -> {
                currentTheme = index;
                updateVisuals();
                updateThemeCircles(themeRow, themeCircleSize);
            });
            themeRow.addView(circle);
        }
        updateThemeCircles(themeRow, themeCircleSize);

        // === SECTION: LADO ===
        card.addView(createSectionLabel("LADO DEL JUGADOR 1", TEXT_DIM));
        Button sideBtn = new Button(this);
        sideBtn.setText("IZQUIERDA");
        sideBtn.setTextColor(TEXT_WHITE);
        sideBtn.setTextSize(14);
        sideBtn.setAllCaps(true);
        GradientDrawable sideBg = new GradientDrawable();
        sideBg.setColor(SECTION_BG);
        sideBg.setCornerRadius(dpToPx(8));
        sideBg.setStroke(1, BORDER);
        sideBtn.setBackground(sideBg);
        sideBtn.setPadding(dpToPx(30), dpToPx(10), dpToPx(30), dpToPx(10));
        LinearLayout.LayoutParams sideLp = new LinearLayout.LayoutParams(-1, -2);
        sideLp.setMargins(dpToPx(24), 0, dpToPx(24), dpToPx(4));
        sideBtn.setLayoutParams(sideLp);
        sideBtn.setOnClickListener(v2 -> {
            player1IsLeft = !player1IsLeft;
            sideBtn.setText(player1IsLeft ? "IZQUIERDA" : "DERECHA");
            sideBg.setColor(Color.parseColor(player1IsLeft ? "#1c1c1c" : "#003D2F"));
            sideBtn.setBackground(sideBg);
        });
        card.addView(sideBtn);

        // Hint
        TextView hint = new TextView(this);
        hint.setText("Auricular o teclado: Espacio, Vol, F, A, L");
        hint.setTextColor(TEXT_MUTED);
        hint.setTextSize(11);
        hint.setGravity(Gravity.CENTER);
        hint.setPadding(0, dpToPx(12), 0, dpToPx(8));
        card.addView(hint);

        // Footer
        LinearLayout footerBtns = new LinearLayout(this);
        footerBtns.setOrientation(LinearLayout.HORIZONTAL);
        footerBtns.setGravity(Gravity.CENTER);
        footerBtns.setPadding(0, dpToPx(4), 0, dpToPx(8));
        card.addView(footerBtns);

        Button githubBtn = new Button(this);
        githubBtn.setText("GitHub");
        githubBtn.setTextColor(TEXT_MUTED);
        githubBtn.setBackgroundColor(Color.TRANSPARENT);
        githubBtn.setPadding(dpToPx(24), dpToPx(8), dpToPx(24), dpToPx(8));
        githubBtn.setTextSize(14);
        githubBtn.setAllCaps(false);
        githubBtn.setOnClickListener(v -> {
            Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/ElalChico"));
            startActivity(i);
        });
        footerBtns.addView(githubBtn);

        TextView sep = new TextView(this);
        sep.setText("  |  ");
        sep.setTextColor(BORDER);
        sep.setTextSize(14);
        footerBtns.addView(sep);

        Button exitBtn = new Button(this);
        exitBtn.setText("Salir");
        exitBtn.setTextColor(Color.parseColor("#ff5555"));
        exitBtn.setBackgroundColor(Color.TRANSPARENT);
        exitBtn.setPadding(dpToPx(24), dpToPx(8), dpToPx(24), dpToPx(8));
        exitBtn.setTextSize(14);
        exitBtn.setAllCaps(false);
        exitBtn.setOnClickListener(v -> {
            stopService(new Intent(this, ClockMediaService.class));
            finishAndRemoveTask();
        });
        footerBtns.addView(exitBtn);

        return overlay;
    }
    
    private void updateThemeCircles(LinearLayout row, int size) {
        int borderPx = dpToPx(3);
        for (int i = 0; i < row.getChildCount(); i++) {
            View c = row.getChildAt(i);
            GradientDrawable gd = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                    new int[]{THEME_GRADIENTS[i][0], THEME_GRADIENTS[i][1]});
            gd.setShape(GradientDrawable.OVAL);
            if (i == currentTheme) {
                gd.setStroke(borderPx, Color.WHITE);
            }
            c.setBackground(gd);
        }
    }
    
    private int dpToPx(int dp) {
        return (int) (dp * getResources().getDisplayMetrics().density + 0.5f);
    }

    private TextView createLabel(String text) {
        TextView lbl = new TextView(this);
        lbl.setText(text);
        lbl.setTextColor(Color.parseColor("#888888"));
        lbl.setTextSize(11);
        lbl.setPadding(0, dpToPx(20), 0, dpToPx(5));
        return lbl;
    }

    private void stylePresetBtn(Button btn, boolean selected, int accentColor) {
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dpToPx(6));
        if (selected) {
            bg.setColor(accentColor);
            bg.setStroke(0, accentColor);
            btn.setTextColor(Color.BLACK);
        } else {
            bg.setColor(Color.parseColor("#111111"));
            bg.setStroke(1, Color.parseColor("#2a2a2a"));
            btn.setTextColor(Color.parseColor("#888888"));
        }
        btn.setBackground(bg);
    }

    private void updateCustomLabel(TextView label, boolean isOpen, int accentColor) {
        label.setText(isOpen ? "Ocultar" : "Personalizar tiempo");
        label.setTextColor(isOpen ? accentColor : Color.parseColor("#888888"));
    }

    private TextView createSectionLabel(String text, int color) {
        TextView lbl = new TextView(this);
        lbl.setText(text);
        lbl.setTextColor(color);
        lbl.setTextSize(11);
        lbl.setLetterSpacing(0.1f);
        lbl.setTypeface(null, Typeface.BOLD);
        lbl.setPadding(dpToPx(8), dpToPx(16), 0, dpToPx(6));
        return lbl;
    }

    private TextView createSmallLabel(String text, int color) {
        TextView lbl = new TextView(this);
        lbl.setText(text);
        lbl.setTextColor(color);
        lbl.setTextSize(10);
        lbl.setLetterSpacing(0.08f);
        lbl.setGravity(Gravity.CENTER);
        lbl.setPadding(0, dpToPx(2), 0, dpToPx(4));
        return lbl;
    }

    // [Rest of methods: processMove, startTimer, endGame, updateDisplay, updateVisuals, ... kept the same as before]

    public void processMove() {
        if (setupOverlay.getVisibility() == View.VISIBLE) return;
        if (gameOverModal.getVisibility() == View.VISIBLE) return;
        if (gamePaused) return;
        if (state.equals(STATE_IDLE)) {
            state = STATE_P1;
            startTimer();
            updateVisuals();
            return;
        }
        if (state.equals(STATE_P1)) {
            time1 += increment;
            state = STATE_P2;
        } else {
            time2 += increment;
            state = STATE_P1;
        }
        updateDisplay();
        updateVisuals();
    }

    private void startTimer() {
        stopTimer();
        timerRunnable = new Runnable() {
            @Override
            public void run() {
                if (state.equals(STATE_P1)) {
                    time1--;
                    if (time1 <= 0) { endGame(1); return; }
                } else if (state.equals(STATE_P2)) {
                    time2--;
                    if (time2 <= 0) { endGame(2); return; }
                }
                updateDisplay();
                timerHandler.postDelayed(this, 1000);
            }
        };
        timerHandler.postDelayed(timerRunnable, 1000);
    }

    private void stopTimer() {
        if (timerRunnable != null) timerHandler.removeCallbacks(timerRunnable);
    }

    private void endGame(int loser) {
        stopTimer();
        state = STATE_IDLE;
        updateVisuals();
        tvLoser.setText("Jugador " + loser);
        gameOverModal.setVisibility(View.VISIBLE);
        configBtn.setVisibility(View.GONE);
        pauseBtn.setVisibility(View.GONE);
        gamePaused = false;

        final ToneGenerator[] toneGen = new ToneGenerator[1];
        try {
            toneGen[0] = new ToneGenerator(AudioManager.STREAM_ALARM, ToneGenerator.MAX_VOLUME);
            toneGen[0].startTone(ToneGenerator.TONE_CDMA_ALERT_AUTOREDIAL_LITE, 1500);
        } catch (Exception e) {
            try {
                if (toneGen[0] != null) toneGen[0].release();
                toneGen[0] = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, ToneGenerator.MAX_VOLUME);
                toneGen[0].startTone(ToneGenerator.TONE_CDMA_ALERT_CALL_GUARD, 1000);
            } catch (Exception ignored) {}
        }
        final ToneGenerator finalTg = toneGen[0];
        if (finalTg != null) {
            new Handler(Looper.getMainLooper()).postDelayed(() -> {
                try { finalTg.release(); } catch (Exception ignored) {}
            }, 2000);
        }
    }

    private void resetGame() {
        time1 = initialSeconds;
        time2 = initialSeconds;
        state = STATE_IDLE;
        updateDisplay();
        updateVisuals();
    }

    private void updateDisplay() {
        tvTime1.setText(formatTime(time1));
        tvTime2.setText(formatTime(time2));

        tvTime1.setTextColor(time1 <= 10 && time1 > 0 ? Color.RED
                : state.equals(STATE_P1) ? Color.BLACK : Color.parseColor("#555555"));
        tvTime2.setTextColor(time2 <= 10 && time2 > 0 ? Color.RED
                : state.equals(STATE_P2) ? Color.BLACK : Color.parseColor("#555555"));

        String json = "{\"p1\":\"" + formatTime(time1) + "\",\"p2\":\"" + formatTime(time2) + "\",\"active\":\"" + state + "\",\"total\":\"" + formatTime(initialSeconds) + "\"}";
        timeData.set(json);
        if (clockSender != null) clockSender.sendNow();
    }

    private void updateVisuals() {
        int[] activeGrad = THEME_GRADIENTS[currentTheme];
        GradientDrawable activeGd = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM, activeGrad);

        if (gamePaused) {
            panel1.setBackgroundColor(INACTIVE_BG);
            panel2.setBackgroundColor(INACTIVE_BG);
            tvTime1.setTextColor(Color.parseColor("#555555"));
            tvLabel1.setTextColor(Color.parseColor("#444444"));
            tvBadge1.setTextColor(Color.parseColor("#333333"));
            tvTime2.setTextColor(Color.parseColor("#555555"));
            tvLabel2.setTextColor(Color.parseColor("#444444"));
            tvBadge2.setTextColor(Color.parseColor("#333333"));
            return;
        }

        if (state.equals(STATE_P1)) {
            panel1.setBackground(activeGd);
            panel2.setBackgroundColor(INACTIVE_BG);
            tvTime1.setTextColor(Color.BLACK);
            tvLabel1.setTextColor(Color.BLACK);
            tvBadge1.setTextColor(Color.BLACK);
            tvTime2.setTextColor(Color.parseColor("#555555"));
            tvLabel2.setTextColor(Color.parseColor("#444444"));
            tvBadge2.setTextColor(Color.parseColor("#333333"));
        } else if (state.equals(STATE_P2)) {
            panel1.setBackgroundColor(INACTIVE_BG);
            panel2.setBackground(activeGd);
            tvTime1.setTextColor(Color.parseColor("#555555"));
            tvLabel1.setTextColor(Color.parseColor("#444444"));
            tvBadge1.setTextColor(Color.parseColor("#333333"));
            tvTime2.setTextColor(Color.BLACK);
            tvLabel2.setTextColor(Color.BLACK);
            tvBadge2.setTextColor(Color.BLACK);
        } else {
            panel1.setBackgroundColor(INACTIVE_BG);
            panel2.setBackgroundColor(INACTIVE_BG);
            tvTime1.setTextColor(Color.parseColor("#555555"));
            tvLabel1.setTextColor(Color.parseColor("#444444"));
            tvBadge1.setTextColor(Color.parseColor("#333333"));
            tvTime2.setTextColor(Color.parseColor("#555555"));
            tvLabel2.setTextColor(Color.parseColor("#444444"));
            tvBadge2.setTextColor(Color.parseColor("#333333"));
        }

        configBtn.setVisibility(gameInProgress ? View.VISIBLE : View.GONE);
        pauseBtn.setVisibility(gameInProgress ? View.VISIBLE : View.GONE);
    }

    private String formatTime(int totalSeconds) {
        if (totalSeconds < 0) totalSeconds = 0;
        int m = totalSeconds / 60;
        int s = totalSeconds % 60;
        return String.format("%02d:%02d", m, s);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
            switch (event.getKeyCode()) {
                case KeyEvent.KEYCODE_VOLUME_UP:
                case KeyEvent.KEYCODE_VOLUME_DOWN:
                case KeyEvent.KEYCODE_HEADSETHOOK:
                case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                case KeyEvent.KEYCODE_MEDIA_STOP:
                case KeyEvent.KEYCODE_MEDIA_NEXT:
                case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                    processMove();
                    return true;
                case KeyEvent.KEYCODE_ASSIST:
                    return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (event.getRepeatCount() == 0) {
            switch (keyCode) {
                case KeyEvent.KEYCODE_VOLUME_UP:
                case KeyEvent.KEYCODE_VOLUME_DOWN:
                case KeyEvent.KEYCODE_HEADSETHOOK:
                case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                case KeyEvent.KEYCODE_MEDIA_STOP:
                case KeyEvent.KEYCODE_MEDIA_NEXT:
                case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                    processMove();
                    return true;
                case KeyEvent.KEYCODE_ASSIST:
                    return true;
            }
        }
        return super.onKeyDown(keyCode, event);
    }

    private void requestAudioFocus() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            AudioAttributes attrs = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_GAME)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                    .build();
            audioFocusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                    .setAudioAttributes(attrs)
                    .setWillPauseWhenDucked(true)
                    .setOnAudioFocusChangeListener(focusChange -> {})
                    .build();
            audioManager.requestAudioFocus(audioFocusRequest);
        } else {
            audioManager.requestAudioFocus(null, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
        }
    }

    private void setupMediaSession() {
        mediaSession = new MediaSession(this, "ChessClock");
        mediaSession.setCallback(new MediaSession.Callback() {
            @Override
            public boolean onMediaButtonEvent(Intent mediaButtonIntent) {
                KeyEvent event = mediaButtonIntent.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
                if (event != null && event.getAction() == KeyEvent.ACTION_DOWN) {
                    switch (event.getKeyCode()) {
                        case KeyEvent.KEYCODE_HEADSETHOOK:
                        case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                        case KeyEvent.KEYCODE_MEDIA_STOP:
                        case KeyEvent.KEYCODE_MEDIA_NEXT:
                        case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                            processMove();
                            return true;
                        case KeyEvent.KEYCODE_ASSIST:
                            return true;
                    }
                }
                return super.onMediaButtonEvent(mediaButtonIntent);
            }
        });
        mediaSession.setActive(true);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Intent mediaIntent = new Intent(this, MediaButtonReceiver.class);
            mediaIntent.setAction(Intent.ACTION_MEDIA_BUTTON);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                flags |= PendingIntent.FLAG_IMMUTABLE;
            }
            PendingIntent pi = PendingIntent.getBroadcast(this, 0, mediaIntent, flags);
            mediaSession.setMediaButtonReceiver(pi);
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (timeServer != null) timeServer.stop();
        if (clockSender != null) clockSender.stop();
        stopTimer();
        if (mediaSession != null) {
            mediaSession.setActive(false);
            mediaSession.release();
        }
        if (audioFocusRequest != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            audioManager.abandonAudioFocusRequest(audioFocusRequest);
        }
        unregisterReceiver(mediaButtonReceiver);
        stopService(new Intent(this, ClockMediaService.class));
    }
}