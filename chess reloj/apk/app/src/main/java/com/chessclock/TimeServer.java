package com.chessclock;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.atomic.AtomicReference;
import android.util.Log;

public class TimeServer {

    private final int port;
    private final AtomicReference<String> timeData;
    private ServerSocket serverSocket;
    private volatile boolean running = false;

    public TimeServer(int port, AtomicReference<String> timeData) {
        this.port = port;
        this.timeData = timeData;
    }

    public void start() {
        if (running) return;
        running = true;
        new Thread(this::run, "TimeServer").start();
    }

    public void stop() {
        running = false;
        try {
            if (serverSocket != null) serverSocket.close();
        } catch (IOException ignored) {}
    }

    private void run() {
        try {
            serverSocket = new ServerSocket();
            serverSocket.setReuseAddress(true);
            serverSocket.bind(new InetSocketAddress("0.0.0.0", port));
            Log.i("TimeServer", "Listening on port " + port);
        } catch (IOException e) {
            Log.e("TimeServer", "Failed to start on port " + port + ": " + e.getMessage());
            return;
        }
        while (running) {
            try {
                Socket client = serverSocket.accept();
                handleClient(client);
            } catch (IOException e) {
                if (running) {
                    Log.w("TimeServer", "Accept error: " + e.getMessage());
                    try { Thread.sleep(100); } catch (InterruptedException ignored) {}
                }
            }
        }
    }

    private void handleClient(Socket client) {
        try {
            BufferedReader reader = new BufferedReader(new InputStreamReader(client.getInputStream()));
            String line = reader.readLine();
            boolean isTimeRequest = false;
            if (line != null && line.startsWith("GET /time")) {
                isTimeRequest = true;
            }

            OutputStream out = client.getOutputStream();
            String body;
            if (isTimeRequest) {
                body = timeData.get();
                if (body == null) body = "{\"p1\":\"10:00\",\"p2\":\"10:00\",\"active\":\"idle\"}";
            } else {
                body = "{\"error\":\"not found\"}";
            }

            byte[] bodyBytes = body.getBytes("UTF-8");
            String header = "HTTP/1.1 200 OK\r\n" +
                    "Content-Type: application/json\r\n" +
                    "Content-Length: " + bodyBytes.length + "\r\n" +
                    "Access-Control-Allow-Origin: *\r\n" +
                    "Connection: close\r\n\r\n";
            out.write(header.getBytes("UTF-8"));
            out.write(bodyBytes);
            out.flush();
            out.close();
            reader.close();
            client.close();
        } catch (IOException ignored) {}
    }
}
