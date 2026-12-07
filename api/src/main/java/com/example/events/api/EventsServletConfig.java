package com.example.events.api;

import com.example.events.service.EventService;
import org.springframework.boot.web.servlet.ServletRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Maps {@link EventsServlet} to exactly {@code /events}. Exact mappings take precedence over the
 * DispatcherServlet's default {@code /} mapping, which still serves {@code /actuator/health} and the
 * 404 for other paths.
 */
@Configuration
class EventsServletConfig {
    @Bean
    ServletRegistrationBean<EventsServlet> eventsServlet(EventService service) {
        var registration = new ServletRegistrationBean<>(new EventsServlet(service::accept, service::lookup), "/events");
        registration.setLoadOnStartup(1);
        return registration;
    }
}
