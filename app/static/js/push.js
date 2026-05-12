// Register service worker and handle push subscription
const VAPID_PUBLIC_KEY = ''; // Will be injected from server

async function initPush() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
        console.log('Push not supported');
        return;
    }

    try {
        const registration = await navigator.serviceWorker.register('/static/sw.js');

        const permission = await Notification.requestPermission();
        if (permission !== 'granted') return;

        // Check if already subscribed
        let subscription = await registration.pushManager.getSubscription();
        if (!subscription) {
            // Get VAPID key from server
            const response = await fetch('/api/push/vapid-key');
            const { vapid_key } = await response.json();

            subscription = await registration.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: urlBase64ToUint8Array(vapid_key)
            });

            // Send subscription to server
            await fetch('/api/push/subscribe', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(subscription)
            });
        }
    } catch (err) {
        console.error('Push registration failed:', err);
    }
}

function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - base64String.length % 4) % 4);
    const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    const rawData = window.atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) {
        outputArray[i] = rawData.charCodeAt(i);
    }
    return outputArray;
}

// Auto-initialize: this script is only loaded on pages rendered for
// authenticated users (student.html / admin.html / admin_unified.html).
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initPush);
} else {
    initPush();
}
