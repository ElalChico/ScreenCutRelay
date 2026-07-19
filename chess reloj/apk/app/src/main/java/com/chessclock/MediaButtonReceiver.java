package com.chessclock;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import android.view.KeyEvent;

public class MediaButtonReceiver extends BroadcastReceiver {

    @Override
    public void onReceive(Context context, Intent intent) {
        Log.d("ChessClock", "MediaButtonReceiver.onReceive: " + intent.getAction());
        if (!Intent.ACTION_MEDIA_BUTTON.equals(intent.getAction())) {
            return;
        }

        KeyEvent event = intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
        if (event == null) {
            Log.d("ChessClock", "MediaButtonReceiver: no event");
            return;
        }
        Log.d("ChessClock", "MediaButtonReceiver: action=" + event.getAction() + " keyCode=" + event.getKeyCode());

        if (event.getAction() != KeyEvent.ACTION_DOWN) {
            return;
        }

        int keyCode = event.getKeyCode();
        if (keyCode == KeyEvent.KEYCODE_HEADSETHOOK ||
            keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE ||
            keyCode == KeyEvent.KEYCODE_MEDIA_STOP ||
            keyCode == KeyEvent.KEYCODE_MEDIA_NEXT ||
            keyCode == KeyEvent.KEYCODE_MEDIA_PREVIOUS) {

            Log.d("ChessClock", "MediaButtonReceiver forwarding to activity");
            Intent activityIntent = new Intent(context, MainActivity.class);
            activityIntent.setFlags(
                Intent.FLAG_ACTIVITY_SINGLE_TOP |
                Intent.FLAG_ACTIVITY_REORDER_TO_FRONT |
                Intent.FLAG_ACTIVITY_NEW_TASK
            );
            activityIntent.putExtra("media_button_pressed", true);
            context.startActivity(activityIntent);

            abortBroadcast();
        } else if (keyCode == KeyEvent.KEYCODE_ASSIST) {
            abortBroadcast();
        }
    }
}
