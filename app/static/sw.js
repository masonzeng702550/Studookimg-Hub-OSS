self.addEventListener('push', function(event) {
    const data = event.data ? event.data.json() : {};
    const title = data.title || '自習室提醒';
    const options = {
        body: data.body || '您有一個借用提醒',
        icon: '/static/icon-192.png',
        badge: '/static/icon-72.png',
        data: data.url || '/'
    };
    event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', function(event) {
    event.notification.close();
    event.waitUntil(clients.openWindow(event.notification.data));
});
