-- =============================================================================
-- AI Travel Planner - Idempotent Development Seed Data
-- File: src/database/seed/001_sample_data.sql
-- Seeds: Demo account (traveler@example.com / password123) and sample Rome trip
--        matching the landing page preview and docs/api-contract.md.
-- =============================================================================

BEGIN;

DO $$
DECLARE
    v_user_id INTEGER;
    v_trip_id INTEGER;
    v_day1_id INTEGER;
    v_day2_id INTEGER;
    v_day3_id INTEGER;
BEGIN
    -- -------------------------------------------------------------------------
    -- 1. Demo user account (password: password123)
    -- -------------------------------------------------------------------------
    SELECT id INTO v_user_id
    FROM users
    WHERE LOWER(email) = 'traveler@example.com'
    LIMIT 1;

    IF v_user_id IS NULL THEN
        INSERT INTO users (
            name,
            email,
            password_hash,
            default_currency,
            default_interests
        )
        VALUES (
            'Demo Traveler',
            'traveler@example.com',
            '$2b$12$o1FkQnoCR6DTnJjhSYpvCuNxHyDLeedTGiGdobcGrsBXGTPuuW7fm',
            'USD',
            '["history", "food"]'::jsonb
        )
        RETURNING id INTO v_user_id;
    END IF;

    -- -------------------------------------------------------------------------
    -- 2. Sample Rome trip matching UI preview and docs/api-contract.md
    -- -------------------------------------------------------------------------
    SELECT id INTO v_trip_id
    FROM trips
    WHERE user_id = v_user_id
      AND destination = 'Rome, Italy'
      AND start_date = DATE '2027-06-01'
      AND end_date = DATE '2027-06-03'
      AND is_lower_cost_variant = FALSE
    LIMIT 1;

    IF v_trip_id IS NULL THEN
        INSERT INTO trips (
            user_id,
            destination,
            start_date,
            end_date,
            duration_days,
            travelers_count,
            currency,
            budget_total,
            estimated_total,
            pace,
            interests,
            notes,
            status,
            is_lower_cost_variant,
            parent_trip_id,
            budget_metadata
        )
        VALUES (
            v_user_id,
            'Rome, Italy',
            DATE '2027-06-01',
            DATE '2027-06-03',
            3,
            2,
            'EUR',
            1500.00,
            1324.50,
            'balanced',
            '["history", "food"]'::jsonb,
            'Prefer walking tours.',
            'planned',
            FALSE,
            NULL,
            '{
                "currency": "EUR",
                "is_estimate": true,
                "includes_flights": false,
                "includes_accommodation": true,
                "cost_basis": "destination_profile",
                "cost_profile": "Rome",
                "exchange_rate": 0.92,
                "exchange_rate_timestamp": "2026-12-06T00:00:00Z",
                "notes": "Estimates exclude international flights and travel insurance."
            }'::jsonb
        )
        RETURNING id INTO v_trip_id;
    END IF;

    -- -------------------------------------------------------------------------
    -- 3. 5-category budget breakdown (sum = 1324.50)
    -- -------------------------------------------------------------------------
    INSERT INTO trip_budget_categories (trip_id, category, estimated_amount)
    VALUES
        (v_trip_id, 'Accommodation', 540.00),
        (v_trip_id, 'Food', 360.00),
        (v_trip_id, 'Transportation', 84.50),
        (v_trip_id, 'Attractions & Activities', 250.00),
        (v_trip_id, 'Miscellaneous', 90.00)
    ON CONFLICT (trip_id, category) DO NOTHING;

    -- -------------------------------------------------------------------------
    -- 4. Itinerary days (3 days, balanced pace)
    -- -------------------------------------------------------------------------
    INSERT INTO itinerary_days (trip_id, day_number, title)
    VALUES
        (v_trip_id, 1, 'Ancient Rome'),
        (v_trip_id, 2, 'Vatican & Tiber River'),
        (v_trip_id, 3, 'Villa Borghese & Local Flavours')
    ON CONFLICT (trip_id, day_number) DO NOTHING;

    SELECT id INTO v_day1_id FROM itinerary_days WHERE trip_id = v_trip_id AND day_number = 1;
    SELECT id INTO v_day2_id FROM itinerary_days WHERE trip_id = v_trip_id AND day_number = 2;
    SELECT id INTO v_day3_id FROM itinerary_days WHERE trip_id = v_trip_id AND day_number = 3;

    -- -------------------------------------------------------------------------
    -- 5. Daily activities (inserted idempotently per day)
    -- -------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM activities WHERE day_id = v_day1_id) THEN
        INSERT INTO activities (day_id, period, title, description, category, cost, location, sort_order)
        VALUES
            (v_day1_id, 'Morning', 'Colosseum & Roman Forum', 'Guided entry to the Colosseum followed by the Forum.', 'Attractions & Activities', 64.00, 'Piazza del Colosseo', 0),
            (v_day1_id, 'Afternoon', 'Pantheon & Piazza Navona Walk', 'Stroll from Piazza Venezia to the Pantheon and Piazza Navona.', 'Attractions & Activities', 10.00, 'Centro Storico', 1),
            (v_day1_id, 'Evening', 'Trastevere Trattoria Dinner', 'Sit-down Roman dinner of cacio e pepe and seasonal antipasti.', 'Food', 72.00, 'Trastevere', 2);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM activities WHERE day_id = v_day2_id) THEN
        INSERT INTO activities (day_id, period, title, description, category, cost, location, sort_order)
        VALUES
            (v_day2_id, 'Morning', 'Vatican Museums & Sistine Chapel', 'Timed-entry morning visit to the Vatican Museums and St. Peter''s Square.', 'Attractions & Activities', 76.00, 'Vatican City', 0),
            (v_day2_id, 'Afternoon', 'Castel Sant''Angelo & Borgo Stroll', 'Cross Ponte Sant''Angelo and explore riverside views along the Tiber.', 'Attractions & Activities', 32.00, 'Lungotevere Castello', 1),
            (v_day2_id, 'Evening', 'Campo de'' Fiori Food Tasting', 'Sample Roman suppli, artisanal cheeses, and local wine around the square.', 'Food', 68.00, 'Campo de'' Fiori', 2);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM activities WHERE day_id = v_day3_id) THEN
        INSERT INTO activities (day_id, period, title, description, category, cost, location, sort_order)
        VALUES
            (v_day3_id, 'Morning', 'Borghese Gallery & Gardens', 'Morning art tour followed by a walk through Villa Borghese terraces.', 'Attractions & Activities', 48.00, 'Piazzale Scipione Borghese', 0),
            (v_day3_id, 'Afternoon', 'Testaccio Market & Neighbourhood', 'Explore Rome''s traditional food market for fresh pasta and street snacks.', 'Food', 35.00, 'Testaccio', 1),
            (v_day3_id, 'Evening', 'Spanish Steps & Trevi Fountain', 'Evening walk past Trevi Fountain with artisanal gelato before departure.', 'Food', 18.00, 'Trevi & Spagna', 2);
    END IF;

    -- -------------------------------------------------------------------------
    -- 3. Seeded admin account (password: password123)
    -- -------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM users WHERE LOWER(email) = 'admin@example.com') THEN
        INSERT INTO users (
            name,
            email,
            password_hash,
            default_currency,
            default_interests,
            is_admin
        )
        VALUES (
            'Site Admin',
            'admin@example.com',
            '$2b$12$o1FkQnoCR6DTnJjhSYpvCuNxHyDLeedTGiGdobcGrsBXGTPuuW7fm',
            'USD',
            '["culture", "food"]'::jsonb,
            TRUE
        );
    END IF;
END $$;

COMMIT;
