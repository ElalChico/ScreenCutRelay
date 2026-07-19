package com.chessclock;

import android.util.Log;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

public class ClockSender {

    private final AtomicReference<String> timeData;
    private volatile boolean running = false;
    private String pcUrl = null;
    private String pcIp = null;
    private OnStatusListener statusListener;
    private volatile boolean lastSendOk = false;

    public interface OnStatusListener {
        void onStatusChanged(String status, boolean connected);
    }

    public ClockSender(AtomicReference<String> timeData) {
        this.timeData = timeData;
    }

    public void setOnStatusListener(OnStatusListener listener) {
        this.statusListener = listener;
    }

    public void setPcIp(String ip) {
        if (ip != null && !ip.trim().isEmpty()) {
            this.pcIp = ip.trim();
            this.pcUrl = "http://" + this.pcIp + ":5000/clock_update";
            Log.i("ClockSender", "PC server: " + pcUrl);
        } else {
            this.pcIp = null;
            this.pcUrl = null;
        }
    }

    public boolean isConnected() {
        return pcUrl != null;
    }

    public String getPcIp() {
        return pcIp;
    }

    public boolean isLastSendOk() {
        return lastSendOk;
    }

    public void start() {
        if (running || pcUrl == null) return;
        running = true;
        lastSendOk = false;
        new Thread(this::loop, "ClockSender").start();
        Log.i("ClockSender", "Sender started");
        notifyStatus("Conectando a " + pcIp + "...", false);
    }

    public void stop() {
        running = false;
        lastSendOk = false;
    }

    public void sendNow() {
        if (pcUrl == null) return;
        new Thread(() -> {
            String json = timeData.get();
            if (json != null) send(json);
        }).start();
    }

    private void notifyStatus(String status, boolean connected) {
        if (statusListener != null) {
            statusListener.onStatusChanged(status, connected);
        }
    }

    private void loop() {
        while (running) {
            try {
                String json = timeData.get();
                if (json != null) {
                    send(json);
                }
            } catch (Exception e) {
                Log.w("ClockSender", "Send error: " + e.getMessage());
                lastSendOk = false;
                notifyStatus("Error: " + e.getMessage(), false);
            }
            try {
                Thread.sleep(1000);
            } catch (InterruptedException ignored) {}
        }
    }

    private void send(String json) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(pcUrl);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setConnectTimeout(2000);
            conn.setReadTimeout(2000);
            conn.setDoOutput(true);
            byte[] data = json.getBytes(StandardCharsets.UTF_8);
            OutputStream os = conn.getOutputStream();
            os.write(data);
            os.flush();
            os.close();
            int code = conn.getResponseCode();
            if (code == 200) {
                if (!lastSendOk) {
                    lastSendOk = true;
                    notifyStatus("Transmitiendo a " + pcIp, true);
                }
            } else {
                Log.w("ClockSender", "HTTP " + code);
                lastSendOk = false;
                notifyStatus("Error HTTP " + code, false);
            }
        } catch (Exception e) {
            Log.w("ClockSender", "Connection error: " + e.getMessage());
            lastSendOk = false;
            notifyStatus("Sin conexion a " + pcIp, false);
        } finally {
            if (conn != null) conn.disconnect();
        }
    }
}
